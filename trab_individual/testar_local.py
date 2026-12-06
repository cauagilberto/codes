"""
Script de Teste Local — HelpDesk-TCP (Esqueleto do Aluno).

Use este arquivo para automatizar os cenários de validação exigidos no Critério C13
e gerar o arquivo `evidencias_execucao.txt` antes de compactar sua entrega.
"""

import os
import threading
import time

from cliente import ClienteHelpDesk
from servidor import ServidorHelpDesk


def executar_testes() -> str:
    linhas = []

    def log(texto: str) -> None:
        print(texto)
        linhas.append(texto)

    log("=== INÍCIO DOS TESTES HELPDESK-TCP ===")

    # Sobe o servidor em uma porta livre do sistema operacional (port=0)
    servidor = ServidorHelpDesk(host="127.0.0.1", port=0)
    t = threading.Thread(target=servidor.iniciar, daemon=True)
    t.start()

    while servidor.port == 0:
        time.sleep(0.02)

    porta = servidor.port
    log(f"Servidor iniciado em 127.0.0.1:{porta}")

    try:
        cli = ClienteHelpDesk("127.0.0.1", porta)
        cli.conectar()

        # Exemplo 1: Teste de PING
        resp_ping = cli.requisitar({"comando": "PING"})
        assert resp_ping["status"] == 200
        log(f"[OK] PING -> {resp_ping}")

        # TODO (C13): Adicione abaixo os testes automatizados para:
        # 1. Bloqueio de comando sem autenticação (esperado: 401)
        # 2. Autenticação com credencial inválida (401) e válida (200)
        # 3. Criação de chamados (201)
        # 4. Listagem (200) e Consulta por ID existente (200) e inexistente (404)
        # 5. Atualização / Fechamento de chamado (200 e 404)
        # 6. Comando ou parâmetro inválido (400)
        # 7. Enquadramento de mensagem grande (> 64 KB) e múltiplos clientes simultâneos

        cli.requisitar({"comando": "SAIR"})
        cli.fechar()
        log("=== TESTES CONCLUÍDOS COM SUCESSO ===")
    finally:
        servidor.parar()

    return "\n".join(linhas) + "\n"


if __name__ == "__main__":
    saida = executar_testes()
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evidencias_execucao.txt")
    with open(caminho, "w", encoding="utf-8") as arq:
        arq.write(saida)
