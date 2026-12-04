#!/usr/bin/env python3
"""
Cliente TCP interativo — HelpDesk-TCP (A4 - Redes de Computadores).

O cliente abre um socket TCP (AF_INET + SOCK_STREAM), traduz o que o usuário
digita no terminal em mensagens JSON do protocolo (enquadradas com prefixo de
4 bytes) e exibe as respostas do servidor formatadas.

Decisão de projeto: o cliente NÃO valida os parâmetros localmente. Ele só
traduz a linha digitada em uma requisição; quem valida é o servidor (fonte
única de verdade). Assim é possível enviar comandos inválidos de propósito e
observar os códigos 400 / 401 retornados pelo servidor.

Uso:
    python3 cliente.py [--host 127.0.0.1] [--port 9090] [--timeout 10]

Comandos no prompt (use aspas duplas para valores com espaços):
    AUTH <usuario> <senha>
    OPEN "<titulo>" <BAIXA|MEDIA|ALTA> <descricao>
    LIST [ABERTO|EM_ANDAMENTO|CONCLUIDO]
    UPDATE <id> <ABERTO|EM_ANDAMENTO|CONCLUIDO>
    DELETE <id>
    QUIT
"""

import argparse
import json
import shlex
import socket
import struct
import sys
from typing import Any, Dict, List, Optional

# --------------------------------------------------------------------------- #
# Constantes de configuração (R1)
# --------------------------------------------------------------------------- #
HOST_PADRAO = "127.0.0.1"
PORTA_PADRAO = 9090
TIMEOUT_PADRAO = 10.0  # segundos de espera por uma resposta do servidor

# --------------------------------------------------------------------------- #
# Enquadramento (R2): idêntico ao do servidor — 4 bytes (!I) + payload JSON UTF-8
# --------------------------------------------------------------------------- #
HEADER_FORMAT = "!I"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
MAX_MSG_SIZE = 1024 * 1024

PROMPT = "helpdesk> "

# Como cada comando mapeia os argumentos posicionais para campos do JSON.
PARAMETROS: Dict[str, tuple] = {
    "AUTH": ("usuario", "senha"),
    "OPEN": ("titulo", "prioridade", "descricao"),
    "LIST": ("filtro_status",),
    "UPDATE": ("id", "novo_status"),
    "DELETE": ("id",),
    "QUIT": (),
    "PING": (),
}


class ErroProtocolo(Exception):
    """Quadro ou mensagem que viola as regras do protocolo."""


def recv_exact(sock: socket.socket, num_bytes: int) -> Optional[bytes]:
    """Lê EXATAMENTE `num_bytes` do socket, acumulando em buffer (laço while).

    Retorna None se o servidor fechou a conexão (EOF) antes de qualquer byte;
    levanta ErroProtocolo se o EOF ocorrer no meio da leitura.
    """
    buffer = bytearray()
    while len(buffer) < num_bytes:
        pedaco = sock.recv(min(num_bytes - len(buffer), 65536))
        if pedaco == b"":
            if not buffer:
                return None
            raise ErroProtocolo(f"conexão encerrada no meio de uma mensagem ({len(buffer)} de {num_bytes} bytes)")
        buffer.extend(pedaco)
    return bytes(buffer)


def enviar_mensagem(sock: socket.socket, payload: Dict[str, Any]) -> None:
    """JSON UTF-8 + cabeçalho de 4 bytes com o tamanho; envio com sendall()."""
    corpo = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(corpo) > MAX_MSG_SIZE:
        raise ErroProtocolo(f"requisição excede o limite de {MAX_MSG_SIZE} bytes")
    sock.sendall(struct.pack(HEADER_FORMAT, len(corpo)) + corpo)


def receber_mensagem(sock: socket.socket) -> Optional[Dict[str, Any]]:
    """Lê um quadro completo e devolve o dicionário JSON (None em EOF limpo)."""
    cabecalho = recv_exact(sock, HEADER_SIZE)
    if cabecalho is None:
        return None
    (tamanho,) = struct.unpack(HEADER_FORMAT, cabecalho)
    if tamanho == 0 or tamanho > MAX_MSG_SIZE:
        raise ErroProtocolo(f"tamanho de mensagem inválido recebido do servidor: {tamanho}")
    corpo = recv_exact(sock, tamanho)
    if corpo is None:
        raise ErroProtocolo("conexão encerrada antes do corpo da mensagem")
    try:
        objeto = json.loads(corpo.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ErroProtocolo("resposta do servidor não é um JSON válido") from None
    if not isinstance(objeto, dict):
        raise ErroProtocolo("resposta do servidor não é um objeto JSON")
    return objeto


class ClienteHelpDesk:
    """Encapsula a conexão TCP de um cliente com o servidor HelpDesk-TCP."""

    def __init__(self, host: str = HOST_PADRAO, port: int = PORTA_PADRAO, timeout: float = TIMEOUT_PADRAO) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None

    def conectar(self) -> None:
        """Abre o socket TCP e executa connect((host, port))."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((self.host, self.port))
        except BaseException:  # inclui KeyboardInterrupt: nunca deixar o descritor vazar
            sock.close()
            raise
        self.sock = sock

    def requisitar(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Envia uma requisição e aguarda UMA resposta (modelo requisição/resposta)."""
        if self.sock is None:
            raise ConnectionError("cliente não está conectado")
        enviar_mensagem(self.sock, payload)
        resposta = receber_mensagem(self.sock)
        if resposta is None:
            raise ConnectionError("o servidor encerrou a conexão")
        return resposta

    def fechar(self) -> None:
        """Fecha o socket com segurança (pode ser chamado mais de uma vez)."""
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


# --------------------------------------------------------------------------- #
# Interface de terminal
# --------------------------------------------------------------------------- #
def dividir_linha(linha: str) -> List[str]:
    """Divide a linha em tokens respeitando APENAS aspas duplas.

    O shlex.split() padrão também trata aspas simples como delimitador e falha com
    apóstrofos comuns em português ("d'água"). Aqui só `"` agrupa palavras.
    """
    lexer = shlex.shlex(linha, posix=True)
    lexer.whitespace_split = True
    lexer.quotes = '"'
    lexer.escape = ""
    lexer.commenters = ""
    return list(lexer)


def montar_requisicao(linha: str) -> Optional[Dict[str, Any]]:
    """Traduz a linha digitada em um dicionário de requisição (ou None se vazia)."""
    tokens = dividir_linha(linha)
    if not tokens:
        return None
    comando = tokens[0].upper()
    argumentos = tokens[1:]
    requisicao: Dict[str, Any] = {"comando": comando}

    parametros = PARAMETROS.get(comando)
    if parametros is None:
        return requisicao  # comando desconhecido: o servidor responderá 400

    if comando == "OPEN" and len(argumentos) > len(parametros):
        # Descrição sem aspas: junta as palavras restantes (OPEN "Titulo" ALTA texto livre aqui)
        argumentos = argumentos[:2] + [" ".join(argumentos[2:])]

    for nome, valor in zip(parametros, argumentos):
        if nome == "id" and valor.isascii() and valor.isdigit():
            requisicao[nome] = int(valor)
        else:
            requisicao[nome] = valor

    if len(argumentos) > len(parametros):
        requisicao["extras"] = argumentos[len(parametros):]  # o servidor rejeitará com 400
    return requisicao


def _cortar(texto: Any, largura: int) -> str:
    texto = str(texto)
    return texto if len(texto) <= largura else texto[: largura - 1] + "…"


def exibir_resposta(resposta: Dict[str, Any]) -> None:
    """Formata código de status, mensagem e dados retornados."""
    print(f"\n[{resposta.get('status')} {resposta.get('status_texto', '')}] {resposta.get('mensagem')}")
    dados = resposta.get("dados")
    if dados is None:
        return
    if isinstance(dados, list) and all(isinstance(item, dict) for item in dados):
        if not dados:
            print("  (lista vazia)")
            return
        colunas = [("id", "ID", 4), ("titulo", "TÍTULO", 38), ("prioridade", "PRIORIDADE", 10),
                   ("status", "STATUS", 12), ("autor", "AUTOR", 8), ("criado_em", "CRIADO EM", 25)]
        print("  " + "  ".join(rotulo.ljust(largura) for _, rotulo, largura in colunas))
        for item in dados:
            print("  " + "  ".join(_cortar(item.get(chave, ""), largura).ljust(largura) for chave, _, largura in colunas))
    elif isinstance(dados, dict):
        for chave, valor in dados.items():
            print(f"  {chave}: {valor}")
    else:
        print(json.dumps(dados, indent=2, ensure_ascii=False))


def imprimir_ajuda() -> None:
    print(
        "\nComandos disponíveis (use aspas duplas em valores com espaços):\n"
        "  AUTH <usuario> <senha>\n"
        '  OPEN "<titulo>" <BAIXA|MEDIA|ALTA> <descricao>\n'
        "  LIST [ABERTO|EM_ANDAMENTO|CONCLUIDO]\n"
        "  UPDATE <id> <ABERTO|EM_ANDAMENTO|CONCLUIDO>\n"
        "  DELETE <id>\n"
        "  QUIT\n"
        "  HELP   (ajuda local; não envia nada ao servidor)"
    )


def executar_shell(cliente: ClienteHelpDesk) -> None:
    """Laço interativo: lê comando -> envia -> exibe resposta."""
    imprimir_ajuda()
    while True:
        try:
            linha = input(PROMPT).strip()
        except EOFError:  # Ctrl+D / fim da entrada: sai de forma graciosa
            print()
            try:
                cliente.requisitar({"comando": "QUIT"})
            except (OSError, ErroProtocolo):
                pass
            return

        if not linha:
            continue
        if linha.lower() in ("help", "?", "ajuda"):
            imprimir_ajuda()
            continue

        try:
            requisicao = montar_requisicao(linha)
        except ValueError as exc:
            print(f"[ERRO] Sintaxe inválida na linha digitada: {exc}")
            continue
        if requisicao is None:
            continue

        try:
            resposta = cliente.requisitar(requisicao)
        except socket.timeout:
            print(f"\n[ERRO DE REDE] O servidor não respondeu em {cliente.timeout:.0f} s. Conexão encerrada.")
            return
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            print("\n[ERRO DE REDE] A conexão com o servidor foi interrompida.")
            return
        except ConnectionError as exc:
            print(f"\n[ERRO DE REDE] {exc}.")
            return
        except ErroProtocolo as exc:
            print(f"\n[ERRO DE PROTOCOLO] {exc}.")
            return
        except OSError as exc:
            print(f"\n[ERRO DE REDE] {exc}")
            return

        exibir_resposta(resposta)
        if requisicao["comando"] == "QUIT" and resposta.get("status") == 200:
            return


def _porta(texto: str) -> int:
    try:
        valor = int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"porta inválida: {texto!r}") from None
    if not 1 <= valor <= 65535:
        raise argparse.ArgumentTypeError("a porta deve estar entre 1 e 65535")
    return valor


def main() -> None:
    parser = argparse.ArgumentParser(description="Cliente HelpDesk-TCP (API Socket Python)")
    parser.add_argument("--host", default=HOST_PADRAO, help=f"IP ou hostname do servidor (padrão: {HOST_PADRAO})")
    parser.add_argument("--port", type=_porta, default=PORTA_PADRAO, help=f"Porta TCP do servidor (padrão: {PORTA_PADRAO})")
    parser.add_argument("--timeout", type=float, default=TIMEOUT_PADRAO,
                        help=f"Segundos de espera por resposta (padrão: {TIMEOUT_PADRAO:.0f})")
    args = parser.parse_args()

    cliente = ClienteHelpDesk(host=args.host, port=args.port, timeout=args.timeout)
    try:
        cliente.conectar()
        print(f"Conectado ao servidor HelpDesk-TCP em {args.host}:{args.port}")
        executar_shell(cliente)
    except ConnectionRefusedError:
        print(f"Erro: conexão recusada em {args.host}:{args.port}. O servidor está ativo?", file=sys.stderr)
        sys.exit(1)
    except socket.timeout:
        print(f"Erro: tempo esgotado ao conectar em {args.host}:{args.port}.", file=sys.stderr)
        sys.exit(1)
    except socket.gaierror:
        print(f"Erro: não foi possível resolver o endereço '{args.host}'.", file=sys.stderr)
        sys.exit(1)
    except OSError as exc:
        print(f"Erro de rede: {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nCliente encerrado pelo usuário (Ctrl+C).")
    finally:
        cliente.fechar()


if __name__ == "__main__":
    main()
