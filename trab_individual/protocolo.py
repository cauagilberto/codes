"""
Módulo de Protocolo da Camada de Aplicação — HelpDesk-TCP (Esqueleto do Aluno).

Objetivo (Critérios C02 e C03 da Rubrica):
- Resolver o problema do transporte TCP como fluxo contínuo de bytes (byte-stream)
  implementando enquadramento explícito (Length-Prefix Framing) com cabeçalho de
  4 bytes em ordem de rede (Big-Endian / "!I") + payload JSON em UTF-8.
"""

import json
import socket
import struct
from typing import Any, Dict, Optional

# Constantes de enquadramento (4 bytes unsigned int em Network Byte Order)
HEADER_FORMAT = "!I"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)

# Limite máximo de tamanho por mensagem (1 MiB) para evitar abuso de memória
MAX_MSG_SIZE = 1024 * 1024

# Códigos de estado padronizados da camada de aplicação
STATUS_OK = 200
STATUS_CREATED = 201
STATUS_BAD_REQUEST = 400
STATUS_UNAUTHORIZED = 401
STATUS_NOT_FOUND = 404


class ErroProtocolo(Exception):
    """Exceção lançada quando um quadro viola as regras do protocolo."""
    pass


def recv_exact(sock: socket.socket, num_bytes: int) -> Optional[bytes]:
    """
    Lê exatamente `num_bytes` do socket TCP, lidando com leituras parciais.

    Por que isso é necessário?
    No TCP, uma única chamada `sock.recv(N)` pode retornar menos que `N` bytes
    devido à segmentação na rede ou ao tamanho do buffer do sistema operacional.

    Retorno esperado:
        - `bytes`: exatamente `num_bytes` bytes lidos.
        - `None`: se o par encerrou a conexão (EOF) antes de enviar qualquer byte.

    Exceções:
        - `ErroProtocolo`: se a conexão fechar no meio de uma mensagem incompleta.
    """
    # TODO (C02): Implemente um laço `while` acumulando os bytes recebidos via
    # `sock.recv(...)` até atingir `num_bytes` ou detectar EOF (`b""`).
    # raise NotImplementedError("Implemente a função recv_exact() em protocolo.py")
    buffer = bytearray()
    while len(buffer) < num_bytes:
        pedaco = sock.recv(min(num_bytes - len(buffer), 65536))
        if pedaco == b"":
            if not buffer:
                return None
            raise ErroProtocolo(
                f"conexão encerrda no meio de uma mensagem ({len(buffer)} de {num_bytes} bytes)"
            )
        buffer.extend(pedaco)
    return bytes(buffer)


def enviar_mensagem(sock: socket.socket, payload: Dict[str, Any]) -> None:
    """
    Serializa um dicionário Python em JSON UTF-8, adiciona o cabeçalho de 4 bytes
    com o tamanho do payload (`struct.pack("!I", tamanho)`) e envia via `sendall`.
    """
    # TODO (C02 / C03):
    # 1. Converta `payload` para string JSON e codifique em bytes UTF-8.
    # 2. Valide se o tamanho não ultrapassa `MAX_MSG_SIZE`.
    # 3. Empacote o tamanho em 4 bytes Big-Endian (`struct.pack(HEADER_FORMAT, tamanho)`).
    # 4. Envie cabeçalho + corpo usando `sock.sendall(...)`.
    # raise NotImplementedError("Implemente a função enviar_mensagem() em protocolo.py")
    corpo = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(corpo) > MAX_MSG_SIZE:
        raise ErroProtocolo(f"mensagem excede o limite de {MAX_MSG_SIZE} bytes")
    cabecalo = struct.pack(HEADER_FORMAT,len(corpo))
    sock.sendall(cabecalo + corpo)


def receber_mensagem(sock: socket.socket) -> Optional[Dict[str, Any]]:
    """
    Lê um quadro completo do socket TCP e desserializa o JSON para dicionário.

    Retorno esperado:
        - `dict`: mensagem JSON decodificada.
        - `None`: quando a conexão for encerrada de forma limpa (EOF).

    Exceções:
        - `ErroProtocolo`: se o tamanho for inválido (0 ou > MAX_MSG_SIZE) ou o JSON for inválido.
    """
    # TODO (C02 / C03):
    # 1. Leia `HEADER_SIZE` bytes usando `recv_exact(sock, HEADER_SIZE)`. Se None, retorne None.
    # 2. Desempacote o tamanho com `struct.unpack(HEADER_FORMAT, cabecalho)`.
    # 3. Valide o tamanho (0 < tamanho <= MAX_MSG_SIZE).
    # 4. Leia `tamanho` bytes do corpo usando `recv_exact(sock, tamanho)`.
    # 5. Decodifique UTF-8 e faça `json.loads(...)`, tratando erros com `ErroProtocolo`.
    # raise NotImplementedError("Implemente a função receber_mensagem() em protocolo.py")
    cabecalho = recv_exact(sock, HEADER_SIZE)
    if cabecalho is None:
        return None
    (tamanho,) = struct.unpack(HEADER_FORMAT, cabecalho)
    if tamanho == 0 or tamanho > MAX_MSG_SIZE:
        raise ErroProtocolo(f"tamanho de mensagem inválido: {tamanho}")
    corpo = recv_exact(sock, tamanho)
    if corpo is None:
        raise ErroProtocolo("Conexão encerrada antes do corpo da mensagem")
    try:
        objeto = json.loads(corpo.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ErroProtocolo(f"JSON inválido: {exc}") from None
    if not isinstance(objeto, dict):
        raise ErroProtocolo("a mensagem deve ser um objeto JSON")
    return objeto