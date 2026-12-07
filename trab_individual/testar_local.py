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

        cli2 = ClienteHelpDesk("127.0.0.1", porta)
        cli2.conectar()
        log("Cliente 1 (cli) e Cliente 2 (cli2) conectados simultaneamente ao servidor")

        casos = [
            ("sem AUTH", cli, {"comando": "OPEN", "titulo": "x", "prioridade": "ALTA", "descricao": "y"}, 401, None),
            ("sem AUTH", cli, {"comando": "CRIAR", "titulo": "x", "prioridade": "ALTA", "descricao": "y"}, 401, None),
            ("sem AUTH", cli, {"comando": "LIST"}, 401, None),
            ("sem AUTH", cli, {"comando": "CONSULTAR", "id": 1}, 401, None),
            ("sem AUTH", cli, {"comando": "UPDATE", "id": 1, "status": "CONCLUIDO"}, 401, None),
            ("sem AUTH", cli, {"comando": "DELETE", "id": 1}, 401, None),
            ("sem AUTH", cli, {"comando": "LIST"}, 401, None),
            
            ("senha errada", cli, {"comando": "AUTH", "usuario": "aluno", "senha": "errada"}, 401, "Credenciais"),
            ("senha ausente", cli, {"comando": "AUTH", "usuario": "aluno"}, 400, "senha"),
            ("AUTH ok", cli, {"comando": "AUTH", "usuario": "aluno", "senha": "redes2026"}, 200, "aluno"),
            ("cli autenticado, cli2 NÃO", cli2, {"comando": "LIST"}, 401, None),
            ("AUTH ok", cli2, {"comando": "AUTH", "usuario": "tecnico", "senha": "tcpip"}, 200, "tecnico"),
            # 4. Lista vazia com sucesso
            ("lista vazia", cli, {"comando": "LIST"}, 200, "'dados': []"),

            ("OPEN", cli, {"comando": "OPEN", "titulo": "Impressora do lab 3", "prioridade": "ALTA", "descricao": "Papel atolado"}, 201, "#1"),
            ("CRIAR", cli, {"comando": "CRIAR", "titulo": "Wi-Fi instável", "prioridade": "media", "descricao": "Cai a cada 10 min"}, 201, "#2"),
            ("OPEN do cli2", cli2, {"comando": "OPEN", "titulo": "Trocar mouse", "prioridade": "BAIXA", "descricao": "Duplo clique"}, 201, "#3"),

            ("cli2 vê chamados do cli", cli2, {"comando": "LIST"}, 200, "3 chamado(s)"),
            ("UPDATE do cli", cli, {"comando": "UPDATE", "id": 1, "status": "EM_ANDAMENTO"}, 200, "EM_ANDAMENTO"),
            ("cli2 vê a mudança do cli", cli2, {"comando": "CONSULTAR", "id": 1}, 200, "EM_ANDAMENTO"),
            ("filtro de status", cli2, {"comando": "LISTAR", "filtro_status": "EM_ANDAMENTO"}, 200, "1 chamado(s)"),
            ("CONSULTAR inexistente", cli, {"comando": "CONSULTAR", "id": 99}, 404, None),

            ("UPDATE", cli, {"comando": "UPDATE", "id": 1, "status": "CONCLUIDO"}, 200, "CONCLUIDO"),
            ("UPDATE inexistente", cli, {"comando": "UPDATE", "id": 99, "status": "CONCLUIDO"}, 404, None),
            ("FECHAR", cli, {"comando": "FECHAR", "id": 2, "resolucao": "Roteador trocado"}, 200, "FECHADO"),
            ("FECHAR inexistente", cli, {"comando": "FECHAR", "id": 99}, 404, None),
            ("DELETE pelo cli2", cli2, {"comando": "DELETE", "id": 3}, 200, "removido"),
            ("DELETE repetido", cli, {"comando": "DELETE", "id": 3}, 404, None),
            ("LIST após DELETE", cli, {"comando": "LIST"}, 200, "2 chamado(s)"),

            ("comando desconhecido", cli, {"comando": "FOO"}, 400, "desconhecido"),
            ("sem campo comando", cli, {}, 400, "comando"),
            ("prioridade inválida", cli, {"comando": "OPEN", "titulo": "t", "prioridade": "URGENTE", "descricao": "d"}, 400, "Prioridade"),
            ("descrição ausente", cli, {"comando": "OPEN", "titulo": "t", "prioridade": "ALTA"}, 400, "descricao"),
            ("status inválido", cli, {"comando": "UPDATE", "id": 2, "status": "FINALIZADO"}, 400, "Status"),
            ("id não numérico", cli, {"comando": "UPDATE", "id": "abc", "status": "ABERTO"}, 400, "'id'"),
            ("id ausente", cli, {"comando": "DELETE"}, 400, "'id'"),
            ("filtro inválido", cli, {"comando": "LIST", "filtro_status": "XYZ"}, 400, "Filtro"),
        ]
        for rotulo, quem, requisicao, esperado, trecho in casos:
            resp = quem.requisitar(requisicao)
            assert resp["status"] == esperado, f"{rotulo}: esperado {esperado}, veio {resp}"
            if trecho is not None:
                assert trecho in str(resp), f"{rotulo}: esperava {trecho!r} em {resp}"
            log(f"[OK] ({rotulo}) {requisicao.get('comando', '<sem comando>')} -> {resp['status']} {resp['status_texto']}: {resp['mensagem']}")

        grande = "x" * 70000
        resp = cli.requisitar({"comando": "OPEN", "titulo": "Descrição gigante", "prioridade": "BAIXA", "descricao": grande})
        assert resp["status"] == 201
        log(f"[OK] OPEN com descrição de {len(grande)} caracteres (> 64 KB) -> {resp['status']} {resp ['mensagem']}")
        resp = cli2.requisitar({"comando": "CONSULTAR", "id": resp["dados"]["id"]})
        assert resp["status"] == 200 and resp["dados"]["descricao"] == grande
        log(f"[OK] cli2 consultou o mesmo chamado e recebeu os {len(resp['dados']['descricao'])} caracteres intactos")
        resp = cli2.requisitar({"comando": "LIST"})
        tamanho_resposta = len(str(resp))
        assert resp["status"] == 200 and tamanho_resposta > 65536
        log(f"[OK] LIST devolveu uma resposta de ~{tamanho_resposta} caracteres (> 64 KB) -> {resp['status']} {resp['mensagem']}")

        resp = cli2.requisitar({"comando": "QUIT"})
        assert resp["status"] == 200
        log(f"[OK] cli2 QUIT -> {resp['status']} {resp['status_texto']}: {resp['mensagem']}")
        cli2.fechar()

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
