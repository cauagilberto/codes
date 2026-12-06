#!/usr/bin/env python3
"""
Gerador de evidências — HelpDesk-TCP (A4 - Redes de Computadores).

NÃO faz parte do pacote obrigatório do .zip: é uma ferramenta de apoio.

O que faz:
  1. Sobe servidor.py como PROCESSO independente (porta 9090).
  2. Sobe dois cliente.py reais (A e B) como processos independentes e os
     "digita" via stdin, capturando a saída de cada terminal.
  3. Executa o roteiro da rubrica (AUTH, OPEN, LIST, UPDATE, DELETE, QUIT e os
     erros 400 / 401 / 404), verificando automaticamente cada código esperado.
  4. Usa sockets brutos (framing escrito de forma independente) para provar:
     fragmentação, aglutinação, quadro grande, JSON inválido, quadro vazio,
     desconexão no meio de uma mensagem, RST e tamanho absurdo.
  5. Roda um teste de estresse em OUTRA instância do servidor (porta 9091).
  6. Encerra o servidor com SIGINT (Ctrl+C) e grava evidencias_execucao.txt.

Uso:  python3 testar_local.py
Se alguma verificação falhar, o script aborta com AssertionError (e NÃO grava evidências).
"""

import atexit
import codecs
import os
import platform
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime

DIR = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
HOST = "127.0.0.1"
PORTA = 9090
PORTA_ESTRESSE = 9091
PROMPT = "helpdesk> "
T0 = time.monotonic()


# --------------------------------------------------------------------------- #
# "Terminal" = processo filho com leitura contínua da saída
# --------------------------------------------------------------------------- #
TERMINAIS = []


def _limpar_orfaos() -> None:
    for t in TERMINAIS:
        if t.proc.poll() is None:
            t.proc.kill()


atexit.register(_limpar_orfaos)


class Terminal:
    def __init__(self, nome: str, args: list) -> None:
        self.nome = nome
        kwargs = {}
        if os.name == "posix":
            # Garante que SIGINT não esteja ignorado no filho (herança de nohup/background).
            kwargs["preexec_fn"] = lambda: signal.signal(signal.SIGINT, signal.SIG_DFL)
        self.proc = subprocess.Popen(
            [PY, "-u"] + args, cwd=DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, bufsize=0, **kwargs,
        )
        self._partes = []
        self._lock = threading.Lock()
        self._leitor = threading.Thread(target=self._ler, daemon=True)
        self._leitor.start()
        TERMINAIS.append(self)

    def _ler(self) -> None:
        decodificador = codecs.getincrementaldecoder("utf-8")(errors="replace")
        fd = self.proc.stdout.fileno()
        while True:
            try:
                dados = os.read(fd, 4096)
            except OSError:
                break
            if not dados:
                break
            with self._lock:
                self._partes.append(decodificador.decode(dados))

    def texto(self) -> str:
        with self._lock:
            return "".join(self._partes)

    def esperar(self, padrao: str, desde: int = 0, timeout: float = 10.0) -> int:
        limite = time.monotonic() + timeout
        while time.monotonic() < limite:
            t = self.texto()
            pos = t.find(padrao, desde)
            if pos >= 0:
                return pos + len(padrao)
            time.sleep(0.01)
        raise AssertionError(f"[{self.nome}] timeout esperando {padrao!r}. Saída até agora:\n{self.texto()[-800:]}")

    def digitar(self, linha: str) -> int:
        """Escreve no stdin e injeta o 'eco' do que foi digitado na transcrição (como um terminal real)."""
        with self._lock:
            self._partes.append(linha + "\n")
            marca = sum(len(p) for p in self._partes)
        self.proc.stdin.write((linha + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        return marca

    def finalizar(self, timeout: float = 5.0) -> int:
        try:
            codigo = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            raise AssertionError(f"[{self.nome}] não encerrou em {timeout}s")
        self._leitor.join(2.0)  # garante que toda a saída final foi lida
        return codigo


EVENTOS = []  # linha do tempo: (t, terminal, comando, status)
_LOCK_EVENTOS = threading.Lock()


def comando(term: Terminal, rotulo: str, linha: str, esperado: int, contem: str = None) -> str:
    """Digita um comando no cliente, espera o próximo prompt e valida o código de status."""
    marca = term.digitar(linha)
    if linha.strip().upper() == "QUIT":
        term.finalizar()  # após QUIT o cliente sai: não há novo prompt
        saida = term.texto()[marca:]
    else:
        fim = term.esperar(PROMPT, desde=marca)
        saida = term.texto()[marca:fim]
    m = re.search(r"\[(\d{3}) ([A-Z_]+)\]", saida)
    assert m, f"[{rotulo}] resposta sem código de status para {linha!r}:\n{saida}"
    status = int(m.group(1))
    assert status == esperado, f"[{rotulo}] {linha!r}: esperado {esperado}, veio {status}\n{saida}"
    if contem is not None:
        assert contem in saida, f"[{rotulo}] {linha!r}: esperava {contem!r} na resposta\n{saida}"
    with _LOCK_EVENTOS:
        EVENTOS.append((time.monotonic() - T0, rotulo, linha, f"{m.group(1)} {m.group(2)}"))
    return saida


def iniciar_cliente(rotulo: str, porta: int = PORTA) -> Terminal:
    t = Terminal(f"CLIENTE {rotulo}", ["cliente.py", "--host", HOST, "--port", str(porta)])
    t.esperar(PROMPT)
    return t


def encerrar_com_ctrl_c(term: Terminal) -> int:
    if os.name == "posix":
        term.proc.send_signal(signal.SIGINT)
    else:  # Windows: sem CTRL_C_EVENT confiável para processos filhos
        term.proc.terminate()
    return term.finalizar()


# --------------------------------------------------------------------------- #
# Cliente bruto: framing escrito independentemente do servidor (prova de interoperabilidade)
# --------------------------------------------------------------------------- #
def quadro(corpo: bytes) -> bytes:
    return struct.pack("!I", len(corpo)) + corpo


def ler_exato(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        parte = sock.recv(n - len(buf))
        if not parte:
            raise ConnectionError("EOF")
        buf += parte
    return buf


def ler_quadro(sock: socket.socket) -> str:
    (tam,) = struct.unpack("!I", ler_exato(sock, 4))
    return ler_exato(sock, tam).decode("utf-8")


def status_de(texto_json: str) -> int:
    return int(re.search(r'"status":(\d+)', texto_json).group(1))


def conectar_bruto() -> socket.socket:
    s = socket.create_connection((HOST, PORTA), timeout=5)
    return s


def testes_bruto(log) -> None:
    """Cenários de baixo nível. `log` registra a saída do 'Terminal 4'."""
    auth = b'{"comando":"AUTH","usuario":"admin","senha":"ifes2026"}'
    ping = b'{"comando":"PING"}'

    # T1 — fragmentação: 1 byte por send()
    log("T1) Fragmentação: um AUTH válido enviado 1 BYTE POR VEZ (send com pausa de 15 ms)")
    s = conectar_bruto()
    dados = quadro(auth)
    for i in range(len(dados)):
        s.sendall(dados[i:i + 1])
        time.sleep(0.015)
    r = ler_quadro(s)
    assert status_de(r) == 200
    log(f"    enviados {len(dados)} bytes em {len(dados)} segmentos -> resposta: {r}")

    # T2 — aglutinação: duas mensagens em um único send()
    log("T2) Aglutinação: duas mensagens PING coladas em UM único sendall()")
    s.sendall(quadro(ping) + quadro(ping))
    r1, r2 = ler_quadro(s), ler_quadro(s)
    assert status_de(r1) == 200 and status_de(r2) == 200
    log(f"    resposta 1: {r1}\n    resposta 2: {r2}")

    # T3 — quadro grande (> 64 KB), depois prova de que o fluxo continua alinhado
    log("T3) Quadro grande: requisição de ~200 KB (campo 'padding' desconhecido => 400, mas o quadro inteiro é consumido)")
    grande = b'{"comando":"PING","padding":"' + b"x" * 200_000 + b'"}'
    s.sendall(quadro(grande))
    r = ler_quadro(s)
    assert status_de(r) == 400
    log(f"    enviados {len(grande) + 4} bytes -> resposta: {r}")
    s.sendall(quadro(ping))
    r = ler_quadro(s)
    assert status_de(r) == 200
    log(f"    PING seguinte (fluxo continua sincronizado) -> {r}")

    # T4 — JSON inválido (quadro íntegro, conteúdo ruim): 400 e a sessão continua
    log("T4) JSON inválido dentro de um quadro íntegro")
    s.sendall(quadro(b"{isto nao e json"))
    r = ler_quadro(s)
    assert status_de(r) == 400
    log(f"    -> {r}")
    s.sendall(quadro(b"[1,2,3]"))
    r = ler_quadro(s)
    assert status_de(r) == 400
    log(f"    JSON que não é objeto ([1,2,3]) -> {r}")

    # T5 — mensagem vazia
    log("T5) Mensagem vazia (cabeçalho com tamanho 0)")
    s.sendall(struct.pack("!I", 0))
    r = ler_quadro(s)
    assert status_de(r) == 400
    log(f"    -> {r}")
    s.sendall(quadro(ping))
    assert status_de(ler_quadro(s)) == 200
    log("    PING seguinte -> 200 (a sessão sobreviveu à mensagem vazia)")
    s.close()

    # T6 — corte no meio de uma mensagem
    log("T6) Cliente morre NO MEIO de uma mensagem (cabeçalho diz 100 bytes, só 10 chegam, e fecha)")
    s = conectar_bruto()
    s.sendall(struct.pack("!I", 100) + b"0123456789")
    time.sleep(0.2)
    s.close()
    log("    socket fechado pelo cliente; veja no log do servidor: 'conexão encerrada no meio de uma mensagem'")

    # T7 — RST (ConnectionResetError no servidor)
    log("T7) Cliente derruba a conexão com RST (SO_LINGER 0) logo após autenticar")
    s = conectar_bruto()
    s.sendall(quadro(auth))
    assert status_de(ler_quadro(s)) == 200
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()
    log("    RST enviado; veja no log do servidor o tratamento da interrupção abrupta")

    # T8 — tamanho declarado absurdo
    log("T8) Tamanho declarado absurdo (2 GiB): servidor responde 400 e encerra a sessão, sem alocar memória")
    s = conectar_bruto()
    s.sendall(struct.pack("!I", 0x7FFFFFFF))
    r = ler_quadro(s)
    assert status_de(r) == 400
    log(f"    -> {r}")
    s.settimeout(3)
    assert s.recv(1) == b""
    log("    o servidor fechou a conexão (recv() == b'' no cliente)")
    s.close()
    time.sleep(0.3)


def teste_estresse(log) -> None:
    """8 conexões x 25 OPEN simultâneos contra um servidor separado: IDs devem ser únicos e sequenciais."""
    srv = Terminal("SERVIDOR (estresse)", ["servidor.py", "--host", HOST, "--port", str(PORTA_ESTRESSE)])
    try:
        srv.esperar("escutando")
        ids, erros = [], []
        lock = threading.Lock()
        largada = threading.Barrier(8)

        def trabalhador(n: int) -> None:
            try:
                s = socket.create_connection((HOST, PORTA_ESTRESSE), timeout=10)
                s.sendall(quadro(b'{"comando":"AUTH","usuario":"aluno","senha":"redes2026"}'))
                assert status_de(ler_quadro(s)) == 200
                largada.wait()
                for k in range(25):
                    corpo = ('{"comando":"OPEN","titulo":"t%d-%d","prioridade":"BAIXA","descricao":"d"}' % (n, k)).encode()
                    s.sendall(quadro(corpo))
                    r = ler_quadro(s)
                    assert status_de(r) == 201, r
                    with lock:
                        ids.append(int(re.search(r'"id":(\d+)', r).group(1)))
                s.close()
            except Exception as exc:  # noqa: BLE001
                with lock:
                    erros.append(repr(exc))

        ths = [threading.Thread(target=trabalhador, args=(n,)) for n in range(8)]
        inicio = time.monotonic()
        for t in ths:
            t.start()
        for t in ths:
            t.join(30)
        dur = time.monotonic() - inicio
        assert not erros, erros
        assert len(ids) == 200 and len(set(ids)) == 200, f"IDs duplicados/perdidos: {len(ids)} / {len(set(ids))}"
        assert sorted(ids) == list(range(1, 201)), "IDs não são exatamente 1..200"

        s = socket.create_connection((HOST, PORTA_ESTRESSE), timeout=5)
        s.sendall(quadro(b'{"comando":"AUTH","usuario":"aluno","senha":"redes2026"}'))
        ler_quadro(s)
        s.sendall(quadro(b'{"comando":"LIST"}'))
        total = re.search(r'"mensagem":"(\d+) chamado', ler_quadro(s)).group(1)
        s.close()
        log(f"8 conexões simultâneas x 25 comandos OPEN = 200 requisições em {dur:.2f} s")
        log(f"IDs retornados: {len(ids)} | IDs distintos: {len(set(ids))} | conjunto == {{1..200}}: sim")
        log(f"LIST final no servidor: {total} chamado(s) -> contagem consistente com as 200 criações")
    finally:
        encerrar_com_ctrl_c(srv)


# --------------------------------------------------------------------------- #
# Roteiro principal
# --------------------------------------------------------------------------- #
def main() -> None:
    log4, log6 = [], []

    def l4(m):
        print(m)
        log4.append(m)

    def l6(m):
        print(m)
        log6.append(m)

    # Terminal 5 — servidor desligado: mensagem amigável (ConnectionRefusedError)
    t5 = subprocess.run([PY, "cliente.py", "--port", "9099"], cwd=DIR, capture_output=True, text=True, timeout=10)
    assert t5.returncode == 1 and "conexão recusada" in t5.stderr
    saida5 = f"$ python3 cliente.py --port 9099   (nenhum servidor escutando nesta porta)\n{t5.stderr.rstrip()}\n[código de saída: {t5.returncode}]"

    srv = Terminal("SERVIDOR", ["servidor.py", "--host", HOST, "--port", str(PORTA)])
    srv.esperar("escutando")

    # Conexão ociosa: prova que o accept() não fica bloqueado por um cliente parado
    ocioso = conectar_bruto()

    a = iniciar_cliente("A")
    b = iniciar_cliente("B")

    # ---- 401 antes de AUTH (cliente A) ----
    comando(a, "A", "LIST", 401)
    comando(a, "A", 'OPEN "x" ALTA y', 401)
    comando(a, "A", "UPDATE 1 CONCLUIDO", 401)
    comando(a, "A", "DELETE 1", 401)
    comando(a, "A", "FOO", 400, "Comando desconhecido")          # 400 mesmo sem AUTH
    # ---- AUTH ----
    comando(a, "A", "AUTH aluno senha_errada", 401, "Credenciais inválidas")
    comando(a, "A", "AUTH aluno", 400, "senha")                  # parâmetro ausente
    comando(a, "A", "AUTH aluno redes2026", 200)
    # ---- isolamento de sessão: A autenticado NÃO autentica B ----
    comando(b, "B", "LIST", 401)
    comando(b, "B", "AUTH tecnico tcpip", 200)
    # ---- CRUD ----
    comando(a, "A", "LIST", 200, "lista vazia")
    comando(a, "A", 'OPEN "Impressora do lab 3 nao imprime" ALTA Papel atolado e erro no painel', 201, "#1")
    comando(b, "B", 'OPEN "Wi-Fi instavel na biblioteca" MEDIA Queda de sinal a cada 10 minutos', 201, "#2")
    comando(a, "A", 'OPEN "Trocar mouse" BAIXA Mouse com duplo clique', 201, "#3")

    # Dois clientes enviando OPEN NO MESMO INSTANTE (largada sincronizada)
    barreira = threading.Barrier(2)
    resultados = {}

    def paralelo(term, rotulo, linha):
        barreira.wait()
        resultados[rotulo] = comando(term, rotulo, linha, 201)

    ta = threading.Thread(target=paralelo, args=(a, "A", 'OPEN "Paralelo A" BAIXA enviado ao mesmo tempo que o B'))
    tb = threading.Thread(target=paralelo, args=(b, "B", 'OPEN "Paralelo B" BAIXA enviado ao mesmo tempo que o A'))
    ta.start(); tb.start(); ta.join(10); tb.join(10)
    ids_par = {re.search(r"#(\d+)", resultados[k]).group(1) for k in ("A", "B")}
    assert len(ids_par) == 2, f"IDs duplicados em OPEN simultâneo: {ids_par}"

    saida = comando(b, "B", "LIST", 200, "5 chamado(s)")
    assert "aluno" in saida and "tecnico" in saida            # B enxerga o que A criou
    comando(b, "B", "UPDATE 1 EM_ANDAMENTO", 200)
    saida = comando(a, "A", "LIST EM_ANDAMENTO", 200, "1 chamado(s)")  # A enxerga a alteração de B
    assert "Impressora" in saida
    comando(a, "A", "UPDATE 1 CONCLUIDO", 200)
    comando(a, "A", "UPDATE 99 CONCLUIDO", 404)
    comando(b, "B", "DELETE 3", 200)
    comando(b, "B", "DELETE 3", 404)
    saida = comando(a, "A", "LIST", 200, "4 chamado(s)")
    assert "Trocar mouse" not in saida                        # #3 removido, visível para A
    # ---- 400: validação de entrada ----
    comando(a, "A", 'OPEN "Sem descricao" ALTA', 400, "descricao")
    comando(a, "A", 'OPEN "Prioridade invalida" URGENTE desc', 400, "prioridade")
    comando(a, "A", "UPDATE 2 FINALIZADO", 400, "novo_status")
    comando(b, "B", "UPDATE abc ABERTO", 400, "'id'")
    comando(b, "B", "DELETE", 400, "'id'")
    comando(b, "B", "LIST XYZ", 400, "filtro_status")
    comando(b, "B", "UPDATE 2 ABERTO sobrando", 400, "não reconhecidos")
    comando(b, "B", "PING", 200, "PONG")                      # extra de diagnóstico

    # ---- Terminal 4: framing e desconexões (A e B ainda conectados) ----
    l4("Cliente de baixo nível (socket bruto, framing escrito à parte) conectado ao mesmo servidor enquanto A e B seguem conectados.")
    testes_bruto(l4)

    # ---- Cliente D: processo real morto abruptamente (SIGKILL) ----
    d = iniciar_cliente("D")
    comando(d, "D", "AUTH admin ifes2026", 200)
    d.proc.kill()
    d.finalizar()
    time.sleep(0.3)
    comando(a, "A", "LIST", 200, "4 chamado(s)")              # A não foi afetado pela queda de D

    # ---- QUIT ----
    comando(a, "A", "QUIT", 200, "Sessão encerrada")
    assert a.proc.returncode == 0
    comando(b, "B", "QUIT", 200, "Sessão encerrada")
    assert b.proc.returncode == 0
    ocioso.close()
    time.sleep(0.3)

    # ---- Estresse (instância separada) ----
    l6("Instância separada do servidor em 127.0.0.1:%d (para IDs começarem do 1)" % PORTA_ESTRESSE)
    teste_estresse(l6)

    # ---- Ctrl+C no servidor principal ----
    codigo = encerrar_com_ctrl_c(srv)
    srv.esperar("Ctrl+C")

    # ---- Verificação automática de cobertura ----
    statuses = {int(e[3].split()[0]) for e in EVENTOS}
    comandos = {e[2].split()[0].upper() for e in EVENTOS}
    assert {200, 201, 400, 401, 404} <= statuses, statuses
    assert {"AUTH", "OPEN", "LIST", "UPDATE", "DELETE", "QUIT"} <= comandos, comandos
    comandos_validos = sorted(comandos - {"FOO"})  # FOO é o comando inválido enviado de propósito (400)
    log_srv = srv.texto()
    assert "EOF detectado" in log_srv and "no meio de uma mensagem" in log_srv
    assert "Conexão interrompida abruptamente" in log_srv
    clientes_ao_mesmo_tempo = len(re.findall(r"Cliente conectado", log_srv))

    # ---- Montagem do arquivo de evidências ----
    sep = "=" * 100
    out = []
    out.append(sep)
    out.append("EVIDÊNCIAS DE EXECUÇÃO — HelpDesk-TCP | Redes de Computadores | A4")
    out.append(sep)
    out.append(f"Gerado em : {datetime.now().astimezone().strftime('%d/%m/%Y %H:%M:%S %z')}")
    out.append(f"Ambiente  : Python {platform.python_version()} | {platform.system()} {platform.release()}")
    out.append(f"Servidor  : python3 servidor.py --host {HOST} --port {PORTA}   (processo independente)")
    out.append("Clientes  : dois processos independentes de cliente.py (A e B) conectados SIMULTANEAMENTE,")
    out.append("            mais um cliente D (processo real encerrado à força) e um cliente de baixo nível (socket bruto).")
    out.append("Método    : gerado por script de teste automatizado (testar_local.py) que executa os programas REAIS servidor.py e")
    out.append("            cliente.py como processos independentes e envia as linhas aos clientes via stdin (elas aparecem após o")
    out.append("            prompt 'helpdesk> '). Terminais 1, 2, 3, 5 e 7 = saída bruta dos processos, sem edição. Terminais 4 e 6 =")
    out.append("            log do próprio script (sockets brutos). Cada código de status esperado foi verificado automaticamente.")
    out.append("")
    out.append("MAPA PARA A RUBRICA")
    out.append("  C04 (AUTH/401)      -> Terminal 2 e 3: comandos antes do AUTH recebem 401; A autenticado não autentica B (isolamento).")
    out.append("  C05 (CRUD)          -> Terminal 2 e 3: OPEN, LIST, UPDATE, DELETE; alterações de um cliente visíveis ao outro.")
    out.append("  C06 (QUIT/status)   -> 200, 201, 400, 401, 404 todos exercitados; QUIT encerra A e B com 200.")
    out.append("  C07 (validação)     -> 400 para: comando desconhecido, parâmetro ausente, prioridade/status/id inválidos,")
    out.append("                         parâmetro em excesso, JSON inválido, mensagem vazia (Terminais 2, 3 e 4).")
    out.append("  C08 (concorrência)  -> A, B e conexão ociosa conectados juntos; OPEN simultâneo (barreira) com IDs distintos.")
    out.append("  C09 (Lock)          -> Terminal 6: consistência sob carga (8 conexões x 25 OPEN => 200 IDs únicos e sequenciais).")
    out.append("                         A exclusão mútua em si está no código: RepositorioChamados usa 'with self._lock:' em todo acesso.")
    out.append("  C10 (rede)          -> Terminal 1/4: EOF (b''), corte no meio da mensagem, RST (ConnectionResetError), cliente morto.")
    out.append("  C11 (recursos)      -> 'socket fechado' em toda sessão; Ctrl+C no servidor encerra sem traceback (final do Terminal 1).")
    out.append("  C03 (framing)       -> Terminal 4: fragmentação (1 byte/send), aglutinação (2 msgs/send), quadro de ~200 KB.")
    out.append("")
    out.append("LINHA DO TEMPO DOS COMANDOS (ordem real de execução nos dois clientes; t = segundos desde o início do teste)")
    for t, rot, linha, st in sorted(EVENTOS):
        out.append(f"  t=+{t:6.2f}s  {rot}> {linha[:70]:<70} -> {st}")
    out.append("")

    def bloco(titulo: str, corpo: str) -> None:
        out.append(sep)
        out.append(titulo)
        out.append(sep)
        out.append(corpo.rstrip("\r\n"))
        out.append("")

    bloco("TERMINAL 1 — SERVIDOR  (python3 servidor.py)   [saída completa do processo, de 'escutando' até o Ctrl+C]", log_srv)
    bloco("TERMINAL 2 — CLIENTE A  (python3 cliente.py)   [usuário: aluno]", a.texto())
    bloco("TERMINAL 3 — CLIENTE B  (python3 cliente.py)   [usuário: tecnico]", b.texto())
    bloco("TERMINAL 4 — CLIENTE DE BAIXO NÍVEL (socket bruto) — framing, mensagens inválidas e desconexões", "\n".join(log4))
    bloco("TERMINAL 5 — CLIENTE SEM SERVIDOR (ConnectionRefusedError tratado, sem traceback)", saida5)
    bloco("TERMINAL 6 — TESTE DE ESTRESSE (thread-safety do repositório)", "\n".join(log6))
    bloco("TERMINAL 7 — CLIENTE D (processo real encerrado com kill -9 após AUTH)", d.texto())

    out.append(sep)
    out.append("RESUMO AUTOMÁTICO DE COBERTURA")
    out.append(sep)
    out.append(f"  Comandos válidos testados: {', '.join(comandos_validos)}  (+ FOO, inválido de propósito -> 400)")
    out.append(f"  Códigos de status vistos : {', '.join(str(s) for s in sorted(statuses))}")
    out.append(f"  Conexões atendidas       : {clientes_ao_mesmo_tempo} no servidor principal (A, B, 1 ociosa, D e 4 de baixo nível) — sem traceback")
    out.append(f"  Servidor após Ctrl+C     : código de saída {codigo}")
    out.append(f"  Resultado                : TODAS AS VERIFICAÇÕES PASSARAM")
    out.append("")

    texto = "\n".join(out)
    assert "Traceback" not in texto, "apareceu um traceback nas saídas!"
    caminho = os.path.join(DIR, "evidencias_execucao.txt")
    with open(caminho, "w", encoding="utf-8", newline="\n") as f:
        f.write(texto)
    print(f"\nEvidências gravadas em {caminho} ({len(texto)} bytes). Todas as verificações passaram.")


if __name__ == "__main__":
    main()