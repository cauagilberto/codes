"""
Servidor TCP Concorrente — Sistema HelpDesk-TCP (Esqueleto do Aluno).

Objetivos (Critérios C01, C04 a C11 da Rubrica):
- Criar socket TCP (`AF_INET`, `SOCK_STREAM`) com `SO_REUSEADDR`.
- Atender múltiplos clientes simultaneamente via `threading.Thread`.
- Proteger o repositório compartilhado com `threading.Lock`.
- Implementar os comandos: AUTH, PING, CRIAR, LISTAR, CONSULTAR, ATUALIZAR, FECHAR e SAIR.
"""

import argparse
from datetime import datetime, timezone
import logging
import socket
import threading
from typing import Any, Dict, Optional, Tuple

from protocolo import (
    ErroProtocolo,
    STATUS_BAD_REQUEST,
    STATUS_CREATED,
    STATUS_NOT_FOUND,
    STATUS_OK,
    STATUS_UNAUTHORIZED,
    enviar_mensagem,
    receber_mensagem,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(threadName)s] %(message)s",
)
logger = logging.getLogger("HelpDeskServer")

# Base de usuários válida para autenticação na sessão
USUARIOS_VALIDOS: Dict[str, str] = {
    "aluno": "redes2026",
    "tecnico": "tcpip",
    "admin": "ifes2026",
}

PRIORIDADES_VALIDAS = {"BAIXA", "MEDIA", "ALTA"}
STATUS_CHAMADO_VALIDOS = {"ABERTO", "EM_ANDAMENTO", "FECHADO"}


class RepositorioChamados:
    """
    Armazenamento em memória thread-safe para os chamados de suporte.
    Todas as operações de leitura e escrita devem usar `self._lock` (Critério C10).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chamados: Dict[int, Dict[str, Any]] = {}
        self._proximo_id: int = 1

    def criar(self, titulo: str, descricao: str, prioridade: str, autor: str) -> Dict[str, Any]:
        """Cria um novo chamado com ID sequencial único e status inicial 'ABERTO'."""
        # TODO (C05 / C10): Use `with self._lock:` para gerar o próximo ID,
        # registrar o dicionário do chamado em `self._chamados` e retornar uma cópia.
        # raise NotImplementedError("Implemente RepositorioChamados.criar()")
        with self._lock:
            chamado = {
                "id": self._proximo_id,
                "titulo": titulo,
                "descricao": descricao,
                "status": "ABERTO",
                "autor": autor,
                "criado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), 
                "resolucao": None,
            }
            self._chamados[chamado["id"]] = chamado
            self._proximo_id += 1
            return dict(chamado)

    def listar(self, filtro_status: Optional[str] = None) -> list[Dict[str, Any]]:
        """Retorna a lista de chamados (opcionalmente filtrada por status) ordenada por ID."""
        # TODO (C06 / C10): Use `with self._lock:` para ler `self._chamados` com segurança.
        # raise NotImplementedError("Implemente RepositorioChamados.listar()")
        with self._lock:
            return [
                dict(chamado)
                for _, chamado in sorted(self._chamados.items())
                if filtro_status is None or chamado["status"] == filtro_status
            ]

    def consultar(self, chamado_id: int) -> Optional[Dict[str, Any]]:
        """Busca um chamado pelo ID ou retorna None caso não exista."""
        # TODO (C06 / C10): Use `with self._lock:` para consultar o chamado.
        # raise NotImplementedError("Implemente RepositorioChamados.consultar()")
        with self._lock:
            chamado = self._chamados(chamado_id)
            return dict(chamado) if chamado is not None else None

    def atualizar(
        self,
        chamado_id: int,
        novo_status: str,
        resolucao: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Atualiza o status (e resolução opcional) de um chamado existente."""
        # TODO (C07 / C10): Use `with self._lock:` para atualizar o chamado ou retornar None.
        # raise NotImplementedError("Implemente RepositorioChamados.atualizar()")
        with self._lock:
            chamado = self._chamados.get(chamado_id)
            if chamado is not None:
                return None
            chamado["status"] = novo_status
            if resolucao is not None:
                chamado["resolucao"] = resolucao
            return dict(chamado)


class ServidorHelpDesk:
    """Servidor TCP multithread para atendimento de requisições HelpDesk-TCP."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9090) -> None:
        self.host = host
        self.port = port
        self.repositorio = RepositorioChamados()
        self._sock: Optional[socket.socket] = None
        self._ativo = threading.Event()

    def iniciar(self) -> None:
        """Configura o socket TCP, escuta conexões e dispara uma thread por cliente."""
        # TODO (C01 / C09):
        # 1. Crie `self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)`
        # 2. Configure `SO_REUSEADDR` via `setsockopt`
        # 3. Faça `bind((self.host, self.port))` e `listen(...)`
        # 4. Atualize `self.port = self._sock.getsockname()[1]` (útil se port=0 nos testes)
        # 5. Em laço, aceite conexões com `accept()` e inicie uma `threading.Thread`
        #    apontando para `self._atender_cliente` (NÃO chame `.join()` dentro do loop!).
        # raise NotImplementedError("Implemente ServidorHelpDesk.iniciar()")
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock = sock
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen(50)
            sock.settimeout(1.0)
            self.port = sock.getsockname()[1]
            self._ativo.set()
            logger.info("Servidor HelpDesk-TCP escutando em %s:%d (Ctrl+C para encerrar)", self.host, self.port)

            while self._ativo.is_set():
                try:
                    conn, addr = sock.accept()
                except socket.timeout:
                    continue
                except OSError as exc:
                    if not self._ativo.is_set():
                        break
                    logger.warning("Falha em accpet(): %s", exc)
                    threading.Event().wait(0.1)
                    continue
                threading.Thread(
                    target=self._atender_cliente,
                    args=(conn, addr),
                    name=f"cliente-{addr[1]}",
                    daemon=True,
                ).start()
        except OSError as exc:
            logger.error("Não foi possível iniciar o servidor em %s:%d:%s", self.host, self.port, exc)
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        

    def parar(self) -> None:
        """Encerra o socket principal do servidor de forma segura."""
        self._ativo.clear()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _atender_cliente(self, conn: socket.socket, addr: Tuple[str, int]) -> None:
        """
        Gerencia o ciclo de vida de uma conexão TCP individual.
        Deve manter o estado `usuario_autenticado` isolado nesta thread (Critério C04)
        e fechar `conn` no bloco `finally` (Critério C11).
        """
        usuario_autenticado: Optional[str] = None
        logger.info("Cliente conectado: %s:%d", addr[0], addr[1])

        try:
            # TODO (C04 / C08 / C11):
            # 1. Leia requisições em laço usando `receber_mensagem(conn)`.
            # 2. Trate `ErroProtocolo` respondendo `STATUS_BAD_REQUEST` (400).
            # 3. Se `receber_mensagem` retornar `None`, encerre o laço (EOF do cliente).
            # 4. Processe o comando via `self._processar_comando(...)` e envie a resposta.
            # 5. Se o comando foi `SAIR`, encerre o laço após enviar a resposta.
            # raise NotImplementedError("Implemente ServidorHelpDesk._atender_cliente()")
            conn.settimeout(300.0)

            while self._ativo.is_set():
                try:
                    req = receber_mensagem(conn)
                except ErroProtocolo as exc:
                    logger.warning("Mensagem inválida de %s:%d: %s", addr[0], addr[1], exc)
                    enviar_mensagem(conn, {
                        "status":STATUS_BAD_REQUEST,
                        "status_texto": "BAD_REQUEST",
                        "mensagem": f"Mensagem inválida: {exc}", 
                    })
                    break
                
                if req is None:
                    logger.info("Cliente %s:%d encerrou a conexão (EOF detectado)", addr[0], addr[1])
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
                    logger.info("Cliente %s:%d encerrou a sessão (QUIT/SAIR)", addr[0], addr[1], exc)
                    break
        except (ConnectionResetError, BrokenPipeError, TimeoutError) as exc:
            logger.warning("Conexão interrompida com %s:%d: %s", addr[0], addr[1], exc)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _processar_comando(
        self,
        req: Dict[str, Any],
        usuario_atual: Optional[str],
    ) -> Tuple[Dict[str, Any], bool, Optional[str]]:
        """
        Interpreta o dicionário de requisição e retorna:
        `(dicionario_resposta, deve_encerrar_sessao, usuario_autenticado_atualizado)`

        Comandos obrigatórios:
        - Públicos: `PING` (200), `SAIR` (200), `AUTH` (200 ou 401)
        - Protegidos (exigem autenticação prévia, senão 401):
          `CRIAR` (201), `LISTAR` (200), `CONSULTAR` (200/404), `ATUALIZAR` (200/404), `FECHAR` (200/404)
        - Qualquer comando ou parâmetro inválido deve retornar `400` (STATUS_BAD_REQUEST).
        """
        # TODO (C04 a C08): Implemente o roteamento e validação de todos os comandos.
        # raise NotImplementedError("Implemente ServidorHelpDesk._processar_comando()")
        if not isinstance(req, dict):
            req = {}

        bruto = req.get("comando")
        digitado = bruto.strip().upper() if isinstance(bruto, str) else ""
        comando = {"OPEN": "CRIAR", "LIST": "LISTAR", "UPDATE": "ATUALIZAR", "QUIT": "SAIR"}.get(digitado, digitado)
        protegidos = ("CRIAR", "LISTAR", "CONSULTAR", "ATUALIZAR", "FECHAR", "DELETE")
        usam_id = ("CONSULTAR", "ATUALIZAR", "FECHAR", "DELETE")
        status_validos = STATUS_CHAMADO_VALIDOS | {"CONCLUIDO"}  # CONCLUIDO (PDF) e FECHADO (esqueleto)
        nomes = {
            STATUS_OK: "OK",
            STATUS_CREATED: "CREATED",
            STATUS_BAD_REQUEST: "BAD_REQUEST",
            STATUS_UNAUTHORIZED: "UNAUTHORIZED",
            STATUS_NOT_FOUND: "NOT_FOUND",
        }

        chamado_id = None 
        bruto_id = req.get("id")
        if isinstance(bruto_id, int) and not isinstance(bruto_id, bool): 
            chamado_id = bruto_id
        elif isinstance(bruto_id, str) and bruto_id.strip().isascii() and bruto_id.strip().isdigit():
            chamado_id = int(bruto_id.strip())
        resolucao = req.get("resolucao")
        resolucao_valida = resolucao is None or isinstance(resolucao, str)
        if isinstance(resolucao, str):
            resolucao = resolucao.strip() or None

        status, mensagem, dados, encerrar = STATUS_BAD_REQUEST, "", None, False

        if comando == "":
            mensagem = "Campo 'comando' ausente ou vazio"
        elif comando == "PING":
            status, mensagem = STATUS_OK, "PONG"
        elif comando == "SAIR":
            status, mensagem, encerrar = STATUS_OK, "Sessão encerrada. Até logo!", True
        elif comando == "AUTH":
            usuario, senha = req.get("usuario"), req.get("senha")
            if not (isinstance(usuario, str) and usuario.strip() and isinstance(senha, str) and senha):
                mensagem = "AUTH exige 'usuario' e 'senha' (texto não vazio)"
            elif USUARIOS_VALIDOS.get(usuario.strip()) == senha:
                usuario_atual = usuario.strip()
                status, mensagem = STATUS_OK, f"Autenticado como '{usuario_atual}'"
            else: 
                status, mensagem = STATUS_UNAUTHORIZED, "Credenciais inválidas"
        elif comando not in protegidos:
            mensagem = (
                f"Comando desconhecido: {digitado[:30]!r}. Válidos: AUTH, OPEN/CRIAR, LIST/LISTAR, "
                "CONSULTAR, UPDATE/ATUALIZAR, FECHAR, DELETE, QUIT/SAIR, PING"
            )
        elif usuario_atual is None:
            status, mensagem = STATUS_UNAUTHORIZED, f"Autenticação necessária: execute AUTH antes de {digitado}"
        elif comando in usam_id and chamado_id is None:
            mensagem = f"{digitado} exige o parâmetro 'id' (número inteiro)"
        elif comando == "CRIAR":
            titulo, descricao, prioridade = req.get("titulo"), req.get("descricao"), req.get("prioridade")
            if not all(isinstance(v, str) and v.strip() for v in (titulo, descricao, prioridade)):
                mensagem = f"{digitado} exige 'titulo', 'descricao' e 'prioridade' (texto não vazio)"
            elif prioridade.strip().upper() not in PRIORIDADES_VALIDAS:
                mensagem = "Prioridade inválida: use BAIXA, MEDIA ou ALTA"
            else:
                chamado = self.repositorio.criar(
                    titulo.strip(), descricao.strip(), prioridade.strip().upper(), usuario_atual
                )
                status, mensagem, dados = STATUS_CREATED, f"Chamado #{chamado['id']} criado com sucesso", chamado
        elif comando == "LISTAR":
            filtro = req.get("filtro_status")
            if filtro is None or filtro == "":
                lista = self.repositorio.listar(None)
                status, mensagem, dados = STATUS_OK, f"{len(lista)} chamado(s) encontrado(s)", lista
            elif isinstance(filtro, str) and filtro.strip().upper() in status_validos:
                lista = self.repositorio.listar(filtro.strip().upper())
                status, mensagem, dados = STATUS_OK, f"{len(lista)} chamado(s) encontrado(s)", lista
            else:
                mensagem = "Filtro de status inválido: use ABERTO, EM_ANDAMENTO ou CONCLUIDO (ou FECHADO)"
        elif comando == "CONSULTAR":
            chamado = self.repositorio.consultar(chamado_id)
            if chamado is None:
                status, mensagem = STATUS_NOT_FOUND, f"Chamado #{chamado_id} não encontrado"
            else:
                status, mensagem, dados = STATUS_OK, f"Chamado #{chamado_id} encontrado", chamado
        elif comando in ("ATUALIZAR", "FECHAR"):
            if comando == "FECHAR":
                novo_status = "FECHADO"
            else:
                novo = req.get("status") if req.get("status") is not None else req.get("novo_status")
                novo_status = novo.strip().upper() if isinstance(novo, str) else None
            if novo_status not in status_validos:
                mensagem = "Status inválido: use ABERTO, EM_ANDAMENTO ou CONCLUIDO"
            elif not resolucao_valida:
                mensagem = "O parâmetro 'resolucao' deve ser texto"
            else:
                chamado = self.repositorio.atualizar(chamado_id, novo_status, resolucao)
                if chamado is None:
                    status, mensagem = STATUS_NOT_FOUND, f"Chamado #{chamado_id} não encontrado"
                else:
                    status, mensagem, dados = STATUS_OK, f"Chamado #{chamado_id} atualizado para {novo_status}", chamado
        else:  # DELETE: remoção permanente, protegida pelo MESMO lock do repositório
            with self.repositorio._lock:
                removido = self.repositorio._chamados.pop(chamado_id, None)
            if removido is None:
                status, mensagem = STATUS_NOT_FOUND, f"Chamado #{chamado_id} não encontrado"
            else:
                status, mensagem, dados = STATUS_OK, f"Chamado #{chamado_id} removido permanentemente", removido

        resposta: Dict[str, Any] = {"status": status, "status_texto": nomes[status], "mensagem": mensagem}
        if dados is not None:
            resposta["dados"] = dados
        return resposta, encerrar, usuario_atual


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor HelpDesk-TCP (API Socket Python)")
    parser.add_argument("--host", default="127.0.0.1", help="Endereço IP de escuta (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9090, help="Porta TCP de escuta (padrão: 9090)")
    args = parser.parse_args()

    servidor = ServidorHelpDesk(host=args.host, port=args.port)
    try:
        servidor.iniciar()
    except KeyboardInterrupt:
        logger.info("Servidor encerrado pelo usuário (Ctrl+C).")
        servidor.parar()


if __name__ == "__main__":
    main()

