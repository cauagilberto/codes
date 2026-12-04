#!/usr/bin/env python3
"""
Servidor TCP concorrente — HelpDesk-TCP (A4 - Redes de Computadores).

Resumo da arquitetura
---------------------
* Transporte : socket TCP puro (AF_INET + SOCK_STREAM), somente biblioteca padrão.
* Framing    : Length-Prefix. Cada mensagem = 4 bytes (!I, big-endian) com o tamanho
               do payload + payload JSON em UTF-8. A leitura usa um laço `while`
               acumulativo (recv_exact), pois o TCP é um fluxo de bytes e não
               preserva fronteiras de mensagem.
* Protocolo  : AUTH, OPEN, LIST, UPDATE, DELETE, QUIT (+ PING opcional de diagnóstico).
               Respostas sempre com código 200, 201, 400, 401 ou 404.
* Concorrência: uma thread por cliente; o repositório de chamados é protegido
               por threading.Lock(); o estado de sessão (usuário autenticado) é
               uma variável local de cada thread, portanto isolado por conexão.

Uso:
    python3 servidor.py [--host 127.0.0.1] [--port 9090] [--timeout-ocioso 300]
"""

import argparse
import hmac
import logging
import socket
import struct
import sys
import threading
import time
import json
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

# --------------------------------------------------------------------------- #
# Constantes de configuração (R1)
# --------------------------------------------------------------------------- #
HOST_PADRAO = "127.0.0.1"
PORTA_PADRAO = 9090
TIMEOUT_OCIOSO_PADRAO = 300.0  # segundos sem receber nada de um cliente -> encerra a sessão

# --------------------------------------------------------------------------- #
# Constantes de enquadramento (R2): 4 bytes unsigned int, ordem de rede
# --------------------------------------------------------------------------- #
HEADER_FORMAT = "!I"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # = 4
MAX_MSG_SIZE = 1024 * 1024  # 1 MiB: evita que um cliente peça ao servidor para alocar memória sem limite

# --------------------------------------------------------------------------- #
# Códigos de status da camada de aplicação (R4)
# --------------------------------------------------------------------------- #
STATUS_OK = 200
STATUS_CREATED = 201
STATUS_BAD_REQUEST = 400
STATUS_UNAUTHORIZED = 401
STATUS_NOT_FOUND = 404

STATUS_TEXTO = {
    STATUS_OK: "OK",
    STATUS_CREATED: "CREATED",
    STATUS_BAD_REQUEST: "BAD_REQUEST",
    STATUS_UNAUTHORIZED: "UNAUTHORIZED",
    STATUS_NOT_FOUND: "NOT_FOUND",
}

# --------------------------------------------------------------------------- #
# Domínio do problema (R3)
# --------------------------------------------------------------------------- #
USUARIOS_VALIDOS: Dict[str, str] = {
    "aluno": "redes2026",
    "tecnico": "tcpip",
    "admin": "ifes2026",
}

PRIORIDADES_VALIDAS = ("BAIXA", "MEDIA", "ALTA")
STATUS_CHAMADO_VALIDOS = ("ABERTO", "EM_ANDAMENTO", "CONCLUIDO")

# Campos aceitos em cada comando. Qualquer campo fora desta lista gera 400,
# o que torna a validação de sintaxe estrita (critério C07).
CAMPOS_PERMITIDOS: Dict[str, Set[str]] = {
    "AUTH": {"usuario", "senha"},
    "OPEN": {"titulo", "prioridade", "descricao"},
    "LIST": {"filtro_status"},
    "UPDATE": {"id", "novo_status"},
    "DELETE": {"id"},
    "QUIT": set(),
    "PING": set(),  # extra, não exigido pelo enunciado (diagnóstico)
}
COMANDOS_PROTEGIDOS = {"OPEN", "LIST", "UPDATE", "DELETE"}  # exigem AUTH prévio (401)

MAX_TITULO = 100
MAX_DESCRICAO = 5000

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
)
logger = logging.getLogger("HelpDeskServer")


# =========================================================================== #
# Camada de enquadramento (framing) — R2 / C03
# =========================================================================== #
class ErroProtocolo(Exception):
    """Quadro ou mensagem que viola as regras do protocolo.

    `recuperavel=True`  -> o fluxo de bytes continua alinhado (ex.: JSON inválido
                           dentro de um quadro completo); o servidor responde 400
                           e segue atendendo.
    `recuperavel=False` -> o fluxo não é mais confiável (ex.: conexão cortada no
                           meio do quadro, tamanho absurdo); a sessão é encerrada.
    """

    def __init__(self, mensagem: str, recuperavel: bool = True) -> None:
        super().__init__(mensagem)
        self.recuperavel = recuperavel


def recv_exact(sock: socket.socket, num_bytes: int) -> Optional[bytes]:
    """Lê EXATAMENTE `num_bytes` do socket, acumulando em buffer (laço while).

    Uma única chamada recv(N) pode devolver menos de N bytes (segmentação TCP,
    buffer do SO). Por isso é preciso repetir até completar.

    Retorna:
        bytes : exatamente `num_bytes` bytes.
        None  : EOF limpo (recv() == b"") antes de qualquer byte ser lido.
    Levanta:
        ErroProtocolo : EOF no MEIO da leitura (mensagem truncada).
    """
    buffer = bytearray()
    while len(buffer) < num_bytes:
        pedaco = sock.recv(min(num_bytes - len(buffer), 65536))
        if pedaco == b"":  # EOF: o par fechou a conexão
            if not buffer:
                return None
            raise ErroProtocolo(
                f"conexão encerrada no meio de uma mensagem ({len(buffer)} de {num_bytes} bytes)",
                recuperavel=False,
            )
        buffer.extend(pedaco)
    return bytes(buffer)


def enviar_mensagem(sock: socket.socket, payload: Dict[str, Any]) -> None:
    """Serializa `payload` em JSON UTF-8, prefixa 4 bytes de tamanho e envia tudo."""
    corpo = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(corpo) > MAX_MSG_SIZE:
        raise ErroProtocolo(f"mensagem excede o limite de {MAX_MSG_SIZE} bytes", recuperavel=False)
    # sendall() garante o envio de todos os bytes (send() pode enviar só parte).
    sock.sendall(struct.pack(HEADER_FORMAT, len(corpo)) + corpo)


def receber_mensagem(sock: socket.socket) -> Optional[Dict[str, Any]]:
    """Lê um quadro completo (cabeçalho + corpo) e devolve o dicionário JSON.

    Retorna None quando o par encerrou a conexão de forma limpa (EOF).
    """
    cabecalho = recv_exact(sock, HEADER_SIZE)
    if cabecalho is None:
        return None
    (tamanho,) = struct.unpack(HEADER_FORMAT, cabecalho)

    if tamanho == 0:
        # Quadro vazio: o fluxo continua alinhado (não há corpo a consumir).
        raise ErroProtocolo("mensagem vazia (tamanho 0)", recuperavel=True)
    if tamanho > MAX_MSG_SIZE:
        # Não vale a pena (nem é seguro) consumir `tamanho` bytes: encerra a sessão.
        raise ErroProtocolo(f"tamanho declarado ({tamanho}) excede {MAX_MSG_SIZE}", recuperavel=False)

    corpo = recv_exact(sock, tamanho)
    if corpo is None:
        # EOF logo após o cabeçalho = mensagem truncada, NÃO é um EOF limpo.
        raise ErroProtocolo("conexão encerrada antes do corpo da mensagem", recuperavel=False)

    try:
        objeto = json.loads(corpo.decode("utf-8"))
    except UnicodeDecodeError:
        raise ErroProtocolo("corpo não é UTF-8 válido") from None
    except json.JSONDecodeError as exc:
        raise ErroProtocolo(f"JSON inválido: {exc.msg}") from None
    if not isinstance(objeto, dict):
        raise ErroProtocolo("a mensagem deve ser um objeto JSON ({...})")
    return objeto


# =========================================================================== #
# Camada de aplicação
# =========================================================================== #
def montar_resposta(status: int, mensagem: str, dados: Any = None) -> Dict[str, Any]:
    """Toda resposta carrega código numérico + texto do código + mensagem (R4)."""
    resposta: Dict[str, Any] = {
        "status": status,
        "status_texto": STATUS_TEXTO[status],
        "mensagem": mensagem,
    }
    if dados is not None:
        resposta["dados"] = dados
    return resposta


def agora_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class RequisicaoInvalida(Exception):
    """Parâmetro ausente, mal formado ou fora do domínio -> vira 400 BAD_REQUEST."""


def _campo_texto(req: Dict[str, Any], campo: str, max_len: int, strip: bool = True) -> str:
    valor = req.get(campo)
    if valor is None:
        raise RequisicaoInvalida(f"parâmetro obrigatório ausente: '{campo}'")
    if not isinstance(valor, str):
        raise RequisicaoInvalida(f"o parâmetro '{campo}' deve ser texto")
    if strip:
        valor = valor.strip()
    if not valor.strip():
        raise RequisicaoInvalida(f"o parâmetro '{campo}' não pode ser vazio")
    if len(valor) > max_len:
        raise RequisicaoInvalida(f"o parâmetro '{campo}' excede {max_len} caracteres")
    return valor


def _campo_enum(req: Dict[str, Any], campo: str, validos: Tuple[str, ...]) -> str:
    valor = _campo_texto(req, campo, 30).upper()
    if valor not in validos:
        raise RequisicaoInvalida(f"valor inválido para '{campo}': use um de {', '.join(validos)}")
    return valor


def _campo_id(req: Dict[str, Any]) -> int:
    valor = req.get("id")
    if valor is None:
        raise RequisicaoInvalida("parâmetro obrigatório ausente: 'id'")
    if isinstance(valor, bool):  # em Python, bool é subclasse de int: True não é um ID
        raise RequisicaoInvalida("o parâmetro 'id' deve ser um número inteiro")
    if isinstance(valor, int):
        return valor
    if isinstance(valor, str) and valor.strip().isascii() and valor.strip().isdigit():
        return int(valor.strip())
    raise RequisicaoInvalida("o parâmetro 'id' deve ser um número inteiro")


class RepositorioChamados:
    """Armazenamento em memória thread-safe dos chamados (R5 / C09).

    TODA leitura ou escrita em `_chamados` / `_proximo_id` acontece dentro de
    `with self._lock:`. Cada método faz sua operação inteira (verificar + alterar)
    sob UMA aquisição do lock, evitando a janela "checa -> outra thread altera -> usa".
    Os métodos devolvem CÓPIAS, para que nenhum dict compartilhado vaze para fora
    da seção crítica. O Lock não é reentrante: nenhum método aqui chama outro
    método que também adquira o lock (evita deadlock).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chamados: Dict[int, Dict[str, Any]] = {}
        self._proximo_id: int = 1  # IDs nunca são reaproveitados, mesmo após DELETE

    def criar(self, titulo: str, descricao: str, prioridade: str, autor: str) -> Dict[str, Any]:
        with self._lock:
            agora = agora_iso()
            chamado = {
                "id": self._proximo_id,
                "titulo": titulo,
                "descricao": descricao,
                "prioridade": prioridade,
                "status": "ABERTO",
                "autor": autor,
                "criado_em": agora,
                "atualizado_em": agora,
            }
            self._chamados[chamado["id"]] = chamado
            self._proximo_id += 1
            return dict(chamado)

    def listar(self, filtro_status: Optional[str] = None) -> List[Dict[str, Any]]:
        campos = ("id", "titulo", "prioridade", "status", "autor", "criado_em")
        with self._lock:
            return [
                {campo: c[campo] for campo in campos}
                for _, c in sorted(self._chamados.items())
                if filtro_status is None or c["status"] == filtro_status
            ]

    def atualizar(self, chamado_id: int, novo_status: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            chamado = self._chamados.get(chamado_id)
            if chamado is None:
                return None
            chamado["status"] = novo_status
            chamado["atualizado_em"] = agora_iso()
            return dict(chamado)

    def remover(self, chamado_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            chamado = self._chamados.pop(chamado_id, None)
            return dict(chamado) if chamado is not None else None


class ServidorHelpDesk:
    """Servidor TCP multithread (uma thread por cliente conectado)."""

    def __init__(
        self,
        host: str = HOST_PADRAO,
        port: int = PORTA_PADRAO,
        timeout_ocioso: float = TIMEOUT_OCIOSO_PADRAO,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_ocioso = timeout_ocioso
        self.repositorio = RepositorioChamados()
        self._sock: Optional[socket.socket] = None
        self._ativo = threading.Event()
        # Conexões abertas, para poder fechá-las no desligamento do servidor.
        self._conexoes: Set[socket.socket] = set()
        self._lock_conexoes = threading.Lock()

    # ------------------------------------------------------------------ #
    # Ciclo de vida do socket de escuta (C01)
    # ------------------------------------------------------------------ #
    def iniciar(self) -> None:
        """socket -> SO_REUSEADDR -> bind -> listen -> accept (laço) -> thread por cliente."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock = sock
        try:
            # Permite reiniciar o servidor logo após encerrá-lo (evita "Address already in use"
            # causado por conexões antigas em TIME_WAIT).
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen(50)
            # Timeout curto no accept(): o laço "acorda" a cada 1 s e checa o flag de parada.
            # Sem isso, no Windows o Ctrl+C não interrompe um accept() bloqueado.
            sock.settimeout(1.0)
            self.port = sock.getsockname()[1]  # útil quando port=0 (porta escolhida pelo SO)
            self._ativo.set()
            logger.info("Servidor HelpDesk-TCP escutando em %s:%d (Ctrl+C para encerrar)", self.host, self.port)

            while self._ativo.is_set():
                try:
                    conn, addr = sock.accept()
                except socket.timeout:
                    continue
                except OSError as exc:
                    if not self._ativo.is_set():
                        break  # socket de escuta fechado por parar()
                    logger.warning("Falha em accept(): %s", exc)
                    time.sleep(0.1)
                    continue

                self._registrar_conexao(conn)
                # NÃO se faz join() aqui: o accept() precisa voltar imediatamente
                # a aceitar o próximo cliente enquanto esta thread o atende.
                threading.Thread(
                    target=self._atender_cliente,
                    args=(conn, addr),
                    name=f"cliente-{addr[1]}",
                    daemon=True,
                ).start()
        finally:
            self.parar()

    def parar(self) -> None:
        """Encerra o socket de escuta e as conexões ativas (idempotente)."""
        self._ativo.clear()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        with self._lock_conexoes:
            conexoes = list(self._conexoes)
        for conn in conexoes:
            try:
                conn.shutdown(socket.SHUT_RDWR)  # acorda a thread que está bloqueada em recv()
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass

    def _registrar_conexao(self, conn: socket.socket) -> None:
        with self._lock_conexoes:
            self._conexoes.add(conn)

    def _remover_conexao(self, conn: socket.socket) -> None:
        with self._lock_conexoes:
            self._conexoes.discard(conn)

    # ------------------------------------------------------------------ #
    # Uma thread por cliente (R5 / R6)
    # ------------------------------------------------------------------ #
    def _atender_cliente(self, conn: socket.socket, addr: Tuple[str, int]) -> None:
        """Ciclo de vida de UMA conexão. `usuario_autenticado` é variável local
        da thread: o estado de sessão de um cliente nunca é visto por outro (C04)."""
        usuario_autenticado: Optional[str] = None
        origem = f"{addr[0]}:{addr[1]}"
        logger.info("Cliente conectado: %s", origem)

        try:
            conn.settimeout(self.timeout_ocioso)
            while self._ativo.is_set():
                try:
                    req = receber_mensagem(conn)
                except ErroProtocolo as exc:
                    logger.warning("Mensagem inválida de %s: %s", origem, exc)
                    try:
                        enviar_mensagem(conn, montar_resposta(STATUS_BAD_REQUEST, f"Mensagem inválida: {exc}"))
                    except (OSError, ErroProtocolo):
                        break  # o par já não está lá para ler a resposta
                    if exc.recuperavel:
                        continue
                    break

                if req is None:  # recv() devolveu b"": cliente fechou a conexão
                    logger.info("Cliente %s encerrou a conexão (EOF detectado)", origem)
                    break

                resposta, encerrar, usuario_autenticado = self._processar_comando(req, usuario_autenticado)
                logger.info(
                    "[%s] %s -> %d %s",
                    usuario_autenticado or "-",
                    str(req.get("comando"))[:20],
                    resposta["status"],
                    resposta["status_texto"],
                )
                enviar_mensagem(conn, resposta)
                if encerrar:
                    logger.info("Cliente %s encerrou a sessão com QUIT", origem)
                    break

        except socket.timeout:
            logger.warning("Cliente %s inativo por mais de %.0f s: sessão encerrada", origem, self.timeout_ocioso)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError) as exc:
            logger.warning("Conexão interrompida abruptamente por %s: %s", origem, exc)
        except OSError as exc:
            logger.warning("Erro de rede com %s: %s", origem, exc)
        except Exception:  # defesa final: um bug não pode derrubar o servidor nem as outras threads
            logger.error("Erro inesperado na sessão de %s", origem, exc_info=True)
        finally:
            self._remover_conexao(conn)
            try:
                conn.close()
            except OSError:
                pass
            logger.info("Sessão de %s finalizada; socket fechado", origem)

    # ------------------------------------------------------------------ #
    # Interpretação dos comandos (R3 / R4 / C07)
    # ------------------------------------------------------------------ #
    def _processar_comando(
        self, req: Dict[str, Any], usuario_atual: Optional[str]
    ) -> Tuple[Dict[str, Any], bool, Optional[str]]:
        """Retorna (resposta, deve_encerrar_sessao, usuario_autenticado_atualizado).

        Ordem das verificações (importa para escolher entre 400 e 401):
          1) comando existe?                       senão -> 400
          2) comando protegido sem AUTH?           -> 401
          3) campos desconhecidos?                 -> 400
          4) parâmetros ausentes / fora do domínio -> 400
          5) chamado inexistente                   -> 404
        """
        if not isinstance(req, dict):
            return montar_resposta(STATUS_BAD_REQUEST, "A requisição deve ser um objeto JSON"), False, usuario_atual

        bruto = req.get("comando")
        if not isinstance(bruto, str) or not bruto.strip():
            return montar_resposta(STATUS_BAD_REQUEST, "Campo 'comando' ausente ou vazio"), False, usuario_atual
        comando = bruto.strip().upper()

        if comando not in CAMPOS_PERMITIDOS:
            return (
                montar_resposta(
                    STATUS_BAD_REQUEST,
                    f"Comando desconhecido: {comando[:30]!r}. Válidos: AUTH, OPEN, LIST, UPDATE, DELETE, QUIT",
                ),
                False,
                usuario_atual,
            )

        if comando in COMANDOS_PROTEGIDOS and usuario_atual is None:
            return (
                montar_resposta(
                    STATUS_UNAUTHORIZED,
                    f"Autenticação necessária: execute AUTH <usuario> <senha> antes de {comando}",
                ),
                False,
                usuario_atual,
            )

        extras = sorted(set(req) - {"comando"} - CAMPOS_PERMITIDOS[comando])
        if extras:
            lista = ", ".join(str(campo) for campo in extras)[:100]
            return (
                montar_resposta(STATUS_BAD_REQUEST, f"Parâmetros não reconhecidos para {comando}: {lista}"),
                False,
                usuario_atual,
            )

        try:
            if comando == "AUTH":
                resposta, usuario_atual = self._cmd_auth(req, usuario_atual)
                return resposta, False, usuario_atual
            if comando == "QUIT":
                return montar_resposta(STATUS_OK, "Sessão encerrada. Até logo!"), True, usuario_atual
            if comando == "PING":
                return montar_resposta(STATUS_OK, "PONG"), False, usuario_atual
            if comando == "OPEN":
                return self._cmd_open(req, usuario_atual), False, usuario_atual
            if comando == "LIST":
                return self._cmd_list(req), False, usuario_atual
            if comando == "UPDATE":
                return self._cmd_update(req), False, usuario_atual
            return self._cmd_delete(req), False, usuario_atual  # DELETE
        except RequisicaoInvalida as exc:
            return montar_resposta(STATUS_BAD_REQUEST, str(exc)), False, usuario_atual

    def _cmd_auth(self, req: Dict[str, Any], usuario_atual: Optional[str]) -> Tuple[Dict[str, Any], Optional[str]]:
        usuario = _campo_texto(req, "usuario", 50)
        senha = _campo_texto(req, "senha", 100, strip=False)
        senha_correta = USUARIOS_VALIDOS.get(usuario)
        # compare_digest compara em tempo constante (boa prática contra timing attacks)
        if senha_correta is not None and hmac.compare_digest(senha.encode("utf-8"), senha_correta.encode("utf-8")):
            return montar_resposta(STATUS_OK, f"Autenticado como '{usuario}'"), usuario
        # Credencial errada: 401 e a sessão anterior (se houver) permanece como estava.
        return montar_resposta(STATUS_UNAUTHORIZED, "Credenciais inválidas"), usuario_atual

    def _cmd_open(self, req: Dict[str, Any], autor: Optional[str]) -> Dict[str, Any]:
        titulo = _campo_texto(req, "titulo", MAX_TITULO)
        prioridade = _campo_enum(req, "prioridade", PRIORIDADES_VALIDAS)
        descricao = _campo_texto(req, "descricao", MAX_DESCRICAO)
        chamado = self.repositorio.criar(titulo, descricao, prioridade, autor or "-")
        return montar_resposta(STATUS_CREATED, f"Chamado #{chamado['id']} criado com sucesso", chamado)

    def _cmd_list(self, req: Dict[str, Any]) -> Dict[str, Any]:
        filtro = None
        if req.get("filtro_status") is not None:
            filtro = _campo_enum(req, "filtro_status", STATUS_CHAMADO_VALIDOS)
        chamados = self.repositorio.listar(filtro)
        return montar_resposta(STATUS_OK, f"{len(chamados)} chamado(s) encontrado(s)", chamados)

    def _cmd_update(self, req: Dict[str, Any]) -> Dict[str, Any]:
        chamado_id = _campo_id(req)
        novo_status = _campo_enum(req, "novo_status", STATUS_CHAMADO_VALIDOS)
        chamado = self.repositorio.atualizar(chamado_id, novo_status)
        if chamado is None:
            return montar_resposta(STATUS_NOT_FOUND, f"Chamado #{chamado_id} não encontrado")
        return montar_resposta(STATUS_OK, f"Chamado #{chamado_id} atualizado para {novo_status}", chamado)

    def _cmd_delete(self, req: Dict[str, Any]) -> Dict[str, Any]:
        chamado_id = _campo_id(req)
        chamado = self.repositorio.remover(chamado_id)
        if chamado is None:
            return montar_resposta(STATUS_NOT_FOUND, f"Chamado #{chamado_id} não encontrado")
        return montar_resposta(STATUS_OK, f"Chamado #{chamado_id} removido permanentemente", chamado)


# =========================================================================== #
# Ponto de entrada
# =========================================================================== #
def _porta(texto: str) -> int:
    try:
        valor = int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"porta inválida: {texto!r}") from None
    if not 0 <= valor <= 65535:
        raise argparse.ArgumentTypeError("a porta deve estar entre 0 e 65535")
    return valor


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor HelpDesk-TCP (API Socket Python)")
    parser.add_argument("--host", default=HOST_PADRAO, help=f"Endereço IP de escuta (padrão: {HOST_PADRAO})")
    parser.add_argument("--port", type=_porta, default=PORTA_PADRAO, help=f"Porta TCP de escuta (padrão: {PORTA_PADRAO})")
    parser.add_argument(
        "--timeout-ocioso",
        type=float,
        default=TIMEOUT_OCIOSO_PADRAO,
        help=f"Segundos de inatividade até encerrar a sessão de um cliente (padrão: {TIMEOUT_OCIOSO_PADRAO:.0f})",
    )
    args = parser.parse_args()

    servidor = ServidorHelpDesk(host=args.host, port=args.port, timeout_ocioso=args.timeout_ocioso)
    try:
        servidor.iniciar()
    except KeyboardInterrupt:
        logger.info("Servidor encerrado pelo usuário (Ctrl+C).")
    except OSError as exc:  # porta em uso, host inválido, sem permissão...
        logger.error("Não foi possível iniciar o servidor em %s:%d: %s", args.host, args.port, exc)
        sys.exit(1)
    finally:
        servidor.parar()


if __name__ == "__main__":
    main()
