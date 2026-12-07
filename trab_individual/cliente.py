"""
Cliente TCP Interativo — Sistema HelpDesk-TCP (Esqueleto do Aluno).

Objetivos (Critérios C01, C11 e C12 da Rubrica):
- Conectar-se ao servidor via `socket.socket(socket.AF_INET, socket.SOCK_STREAM)`.
- Enviar requisições e receber respostas usando `protocolo.py`.
- Disponibilizar interface CLI funcional para todas as operações do sistema.
"""

import argparse
import json
import socket
import sys
from typing import Any, Dict

from protocolo import ErroProtocolo, enviar_mensagem, receber_mensagem

class ClienteHelpDesk:
    """Encapsula a conexão TCP de um cliente com o servidor HelpDesk-TCP."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9090, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock: socket.socket | None = None
    def conectar(self) -> None:
        """Abre o socket TCP e conecta ao servidor (`host`, `port`)."""
        # TODO (C01): Instancie `socket.socket(socket.AF_INET, socket.SOCK_STREAM)`,
        # configure `settimeout(self.timeout)` e chame `connect((self.host, self.port))`.
        # raise NotImplementedError("Implemente ClienteHelpDesk.conectar()")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((self.host, self.port))
        except ConnectionRefusedError:
            sock.close()
            raise
        except OSError as exc:
            sock.close()
            print(f"Erro de rede ao conectar em {self.host}: {self.port}: {exc}", file=sys.stderr)
            sys.exit(1)
        except BaseException:
            sock.close()
            raise
        self.sock = sock

    def requisitar(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Envia uma requisição ao servidor e aguarda a resposta."""
        # TODO (C02 / C11):
        # 1. Verifique se `self.sock` está conectado.
        # 2. Envie `payload` com `enviar_mensagem(self.sock, payload)`.
        # 3. Receba a resposta com `receber_mensagem(self.sock)`.
        # 4. Se a resposta for `None`, levante `ConnectionError` (EOF inesperado).
        # raise NotImplementedError("ImplementeClienteHelpDesk.requisitar()")
        if self.sock is None:
            raise ConnectionError("Cliente não está conectado.")
        enviar_mensagem(self.sock, payload)
        resposta = receber_mensagem(self.sock)
        if resposta is None:
            raise ConnectionError("O servidor encerrou a conexão inesperadamente (EOF)")
        return resposta

    def fechar(self) -> None:
        """Fecha o socket do cliente de forma segura."""
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def exibir_resposta(resp: Dict[str, Any]) -> None:
    """Formata e imprime o código de status, mensagem e dados retornados."""
    print(f"\n[Status {resp.get('status')}] {resp.get('mensagem')}")
    if resp.get("dados") is not None:
        print(json.dumps(resp["dados"], indent=2, ensure_ascii=False))


def executar_menu(cliente: ClienteHelpDesk) -> None:
    """Loop interativo CLI para o usuário operar o sistema HelpDesk-TCP."""
    while True:
        print("\n=== MENU HELPDESK-TCP ===")
        print("1. Autenticar (AUTH)")
        print("2. Abrir Chamado (CRIAR)")
        print("3. Listar Chamados (LISTAR)")
        print("4. Consultar Chamado por ID (CONSULTAR)")
        print("5. Atualizar / Fechar Chamado (ATUALIZAR / FECHAR)")
        print("6. Ping de Diagnóstico (PING)")
        print("0. Sair (SAIR)")

        opcao = input("Escolha uma opção: ").strip()

        try:
            if opcao == "1":
                usuario = input("Usuário: ").strip()
                senha = input("Senha: ").strip()
                resp = cliente.requisitar({"comando": "AUTH", "usuario": usuario, "senha": senha})
                exibir_resposta(resp)

            elif opcao == "2":
                # TODO (C12): Colete `titulo`, `descricao` e `prioridade` e envie o comando `CRIAR`.
                # print("TODO: Implementar opção 2 (CRIAR)")
                titulo = input("Título: ").strip()
                descricao = input("Descricao: ").strip()
                prioridade = input("Prioridade (BAIXA, MEDIA, ALTA): ").strip()
                resp = cliente.requisitar(
                    {"comando": "CRIAR", "titulo": titulo, "descricao": descricao, "prioridade": prioridade}
                )
                exibir_resposta(resp)

            elif opcao == "3":
                # TODO (C12): Colete filtro opcional de status e envie o comando `LISTAR`.
                # print("TODO: Implementar opção 3 (LISTAR)")
                filtro = input("Filtrar por status (ABERTO, EM_ANDAMENTO, CONCLUIDO; Enter = todos): ").strip()
                requisicao = {"comando": "LISTAR"}
                if filtro:
                    requisicao["filtro_status"] = filtro
                exibir_resposta(cliente.requisitar(requisicao))

            elif opcao == "4":
                # TODO (C12): Colete o `id` inteiro do chamado e envie o comando `CONSULTAR`.
                # print("TODO: Implementar opção 4 (CONSULTAR)")
                texto_id = input("ID do chamado: ").strip()
                if texto_id.isascii() and texto_id.isdigit():
                    exibir_resposta(cliente.requisitar({"comando": "CONSULTAR", "id": int(texto_id)}))
                else:
                    print("ID inválido: informe um número inteiro. ")

            elif opcao == "5":
                # TODO (C12): Colete `id`, novo `status` e `resolucao` e envie `ATUALIZAR` ou `FECHAR`.
                # print("TODO: Implementar opção 5 (ATUALIZAR/FECHAR)")
                texto_id = input("ID do chamado: ").strip()
                acao = input("Ação: 1=ATUALIZAR 2=FECHAR 3=DELETE (remover): ").strip
                requisicao = None
                if not (texto_id.isascii() and texto_id.isdigit()):
                    print("ID inválido: informe um número inteiro.")
                elif acao == "1":
                    novo_status = input("Novo status (ABERTO, EM_ANDAMENTO, CONCLUIDO): ").strip()
                    resolucao = input("Resolucao (opicional): ").strip()
                    requisicao = {"comando": "ATUALIZAR", "id": int(texto_id), "status": novo_status}
                    if resolucao: 
                        requisicao["resolucao"] = resolucao
                elif acao == "2":
                    resolucao = input("Resolucao (opicional): ").strip()
                    requisicao = {"comando": "FECHAR", "id": int(texto_id)}
                    if resolucao:
                        requisicao["resolucao"] = resolucao
                elif acao == "3":
                    requisicao = {"comando": "DELETE", "id": int(texto_id)}
                else:
                    print("Ação inválida: escolha 1, 2 ou 3.")
                if requisicao is not None:
                    exibir_resposta(cliente.requisitar(requisicao))

            elif opcao == "6":
                resp = cliente.requisitar({"comando": "PING"})
                exibir_resposta(resp)

            elif opcao == "0":
                resp = cliente.requisitar({"comando": "SAIR"})
                exibir_resposta(resp)
                break

            else:
                print("Opção inválida.")

        except (ConnectionError, ErroProtocolo, OSError) as exc:
            print(f"\n[ERRO DE REDE/PROTOCOLO] {exc}")
            break


def main() -> None:
    parser = argparse.ArgumentParser(description="Cliente HelpDesk-TCP (API Socket Python)")
    parser.add_argument("--host", default="127.0.0.1", help="IP ou hostname do servidor (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9090, help="Porta TCP do servidor (padrão: 9090)")
    args = parser.parse_args()

    cliente = ClienteHelpDesk(host=args.host, port=args.port)
    try:
        cliente.conectar()
        print(f"Conectado ao servidor HelpDesk-TCP em {args.host}:{args.port}")
        executar_menu(cliente)
    except ConnectionRefusedError:
        print(f"Erro: conexão recusada em {args.host}:{args.port}. O servidor está ativo?", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nCliente encerrado pelo usuário.")
    finally:
        cliente.fechar()


if __name__ == "__main__":
    main()
