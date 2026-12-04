# Projeto Prático A4 — Sistema `HelpDesk-TCP`

- **Aluno(a):** `<Preencha seu nome completo>`
- **Matrícula:** `<Preencha sua matrícula>`
- **Disciplina:** Redes de Computadores (BSI — Ifes Serra) — Prof. Gilmar Vassoler

Sistema cliente-servidor para abertura e gerenciamento de chamados de suporte, implementado **somente com a
API de sockets TCP** (`socket`, `AF_INET`, `SOCK_STREAM`) e a biblioteca padrão do Python 3.10+. Sem pacotes
externos e sem frameworks de protocolo.

---

## 1. Como executar

Requisito: Python 3.10 ou superior. Nenhuma instalação (`pip`) é necessária.

### Iniciar o servidor (terminal 1)
```bash
python3 servidor.py --host 127.0.0.1 --port 9090
```
Padrões: `127.0.0.1` e `9090`. Opção extra: `--timeout-ocioso <segundos>` (padrão 300). Encerre com **Ctrl+C**.

### Iniciar um cliente (terminais 2, 3, ...; abra quantos quiser)
```bash
python3 cliente.py --host 127.0.0.1 --port 9090
```
O cliente abre um prompt `helpdesk>`. Valores com espaços vão entre **aspas duplas**:

```text
AUTH <usuario> <senha>
OPEN "<titulo>" <BAIXA|MEDIA|ALTA> <descricao>
LIST [ABERTO|EM_ANDAMENTO|CONCLUIDO]
UPDATE <id> <ABERTO|EM_ANDAMENTO|CONCLUIDO>
DELETE <id>
QUIT
```

Usuários cadastrados no servidor: `aluno / redes2026`, `tecnico / tcpip`, `admin / ifes2026`.

Exemplo de sessão:
```text
helpdesk> AUTH aluno redes2026
[200 OK] Autenticado como 'aluno'
helpdesk> OPEN "Impressora quebrada" ALTA Papel atolado no laboratório 3
[201 CREATED] Chamado #1 criado com sucesso
helpdesk> UPDATE 1 EM_ANDAMENTO
[200 OK] Chamado #1 atualizado para EM_ANDAMENTO
helpdesk> QUIT
[200 OK] Sessão encerrada. Até logo!
```

> O cliente **não valida** parâmetros localmente: ele apenas traduz a linha digitada em uma requisição. Quem
> valida é o servidor. Por isso é possível enviar comandos inválidos de propósito e observar `400`/`401`.

---

## 2. Especificação do protocolo da camada de aplicação

### 2.1 Quadro (frame) na rede

Cada mensagem, nos dois sentidos, é um **quadro** com prefixo de tamanho:

```text
 byte 0      3 4                              4+N-1
 +-----------+--------------------------------+
 |  N (!I)   |  payload: objeto JSON, UTF-8   |
 | 4 octetos |          N octetos             |
 +-----------+--------------------------------+
```

- `N` é um inteiro sem sinal de 32 bits em ordem de rede (*big-endian*): `struct.pack("!I", N)`.
- Validade: `1 <= N <= 1.048.576` (1 MiB). `N = 0` é "mensagem vazia" (→ `400`, a sessão continua).
  `N > 1 MiB` → `400` e a conexão é encerrada (o fluxo deixaria de ser confiável).
- O payload é **um objeto JSON por mensagem**, serializado de forma compacta (sem quebras de linha).

### 2.2 Gramática (EBNF)

```ebnf
quadro        = tamanho , payload ;
tamanho       = 4 octetos (uint32, big-endian) ;       (* = comprimento de payload em octetos *)
payload       = requisicao | resposta ;                (* JSON em UTF-8 *)

requisicao    = "{" , '"comando"' , ":" , nome-cmd , { "," , campo } , "}" ;
nome-cmd      = '"AUTH"' | '"OPEN"' | '"LIST"' | '"UPDATE"' | '"DELETE"' | '"QUIT"' | '"PING"' ;
                (* o nome do comando é case-insensitive; PING é um extra de diagnóstico *)

resposta      = "{" , '"status"' , ":" , codigo , "," ,
                      '"status_texto"' , ":" , texto , "," ,
                      '"mensagem"' , ":" , texto , [ "," , '"dados"' , ":" , valor-json ] , "}" ;
codigo        = 200 | 201 | 400 | 401 | 404 ;
```

### 2.3 Requisições

| Comando | Campos (todos obrigatórios, exceto onde indicado) | Efeito no servidor |
|---|---|---|
| `AUTH`   | `usuario` (texto), `senha` (texto) | Autentica **esta conexão**. |
| `OPEN`   | `titulo` (≤100 car.), `prioridade` ∈ {`BAIXA`,`MEDIA`,`ALTA`}, `descricao` (≤5000 car.) | Cria chamado: ID sequencial único, status `ABERTO`, autor = usuário da sessão, timestamp. |
| `LIST`   | `filtro_status` *(opcional)* ∈ {`ABERTO`,`EM_ANDAMENTO`,`CONCLUIDO`} | Lista chamados (`id`, `titulo`, `prioridade`, `status`, `autor`, `criado_em`). Lista vazia também é `200`. |
| `UPDATE` | `id` (inteiro), `novo_status` ∈ {`ABERTO`,`EM_ANDAMENTO`,`CONCLUIDO`} | Altera o status do chamado. |
| `DELETE` | `id` (inteiro) | Remove permanentemente o chamado. |
| `QUIT`   | *(nenhum)* | Responde `200`, fecha o socket da sessão e libera recursos. |
| `PING`   | *(nenhum)* | *Extra, não exigido:* responde `200 PONG`, sem exigir `AUTH`. |

Qualquer campo não listado para o comando é rejeitado com `400`. Valores de enumeração são aceitos sem
diferenciar maiúsculas/minúsculas (`alta` → `ALTA`).

### 2.4 Respostas e códigos de status

| Código | Nome | Quando |
|---|---|---|
| `200` | OK | `AUTH`, `LIST`, `UPDATE`, `DELETE`, `QUIT` (e `PING`) bem-sucedidos. |
| `201` | CREATED | `OPEN` bem-sucedido; `dados` traz o chamado criado, incluindo o `id`. |
| `400` | BAD_REQUEST | Comando desconhecido ou ausente; campo ausente, vazio, com tipo errado ou fora do domínio; campo não reconhecido; JSON inválido; mensagem vazia. |
| `401` | UNAUTHORIZED | `OPEN`/`LIST`/`UPDATE`/`DELETE` antes de um `AUTH` bem-sucedido; `AUTH` com credenciais incorretas. |
| `404` | NOT_FOUND | `UPDATE`/`DELETE` com `id` inexistente. |

**Ordem de verificação no servidor** (importa para decidir entre 400, 401 e 404):
1. comando desconhecido → `400` (mesmo sem `AUTH`);
2. comando protegido sem `AUTH` → `401` (mesmo que os parâmetros também estejam errados);
3. campos não reconhecidos → `400`;
4. parâmetros ausentes ou fora do domínio → `400`;
5. `id` inexistente → `404`.

### 2.5 Exemplo de troca (JSON dentro dos quadros)

```text
C → S  {"comando":"OPEN","titulo":"Wi-Fi","prioridade":"MEDIA","descricao":"Cai a cada 10 min"}
S → C  {"status":201,"status_texto":"CREATED","mensagem":"Chamado #2 criado com sucesso",
        "dados":{"id":2,"titulo":"Wi-Fi","descricao":"Cai a cada 10 min","prioridade":"MEDIA",
                 "status":"ABERTO","autor":"tecnico","criado_em":"2026-12-04T20:12:13+00:00", ...}}
C → S  {"comando":"DELETE","id":99}
S → C  {"status":404,"status_texto":"NOT_FOUND","mensagem":"Chamado #99 não encontrado"}
```

---

## 3. Estratégia de enquadramento (*framing*) sobre TCP

O TCP entrega um **fluxo contínuo de bytes**: um `send()` do remetente não corresponde a um `recv()` do
destinatário. Uma mensagem pode chegar **fragmentada** (vários `recv()` para uma mensagem) ou **aglutinada**
(uma mensagem seguida da próxima no mesmo `recv()`). Por isso foi adotado o *length-prefix framing*:

1. **Envio** (`enviar_mensagem`): serializa o dicionário em JSON UTF-8, calcula `N`, monta `pack("!I", N) + corpo`
   e envia com `sendall()` (que repete o envio até todos os bytes saírem).
2. **Recepção** (`receber_mensagem`): lê exatamente 4 bytes de cabeçalho, desempacota `N`, valida
   `0 < N <= 1 MiB` e lê exatamente `N` bytes de corpo.
3. **Leitura exata** (`recv_exact`): um laço `while len(buffer) < num_bytes` que acumula os pedaços devolvidos por
   `recv()` até completar a quantidade pedida. Se `recv()` devolver `b""` com o buffer vazio, é um **EOF limpo**
   (o par fechou a conexão, devolve `None`); se devolver `b""` com a mensagem pela metade, é **truncamento**
   (`ErroProtocolo`). Como o laço sempre consome exatamente `N` bytes, a próxima mensagem começa no byte certo,
   mesmo quando duas chegam coladas.

As funções de framing existem **tanto em `servidor.py` quanto em `cliente.py`** (duplicadas de propósito, para
que cada arquivo seja autocontido e a estrutura do pacote seja exatamente a exigida no enunciado).

O limite de 1 MiB impede que um cliente declare um tamanho absurdo e force o servidor a alocar memória sem limite.

---

## 4. Concorrência e sincronização

```text
                         ┌──────────────── servidor.py ────────────────┐
  cliente A ──TCP──┐     │  thread principal: laço accept()            │
  cliente B ──TCP──┼────►│     ├─ Thread "cliente-A": sessão A ──┐     │
  cliente C ──TCP──┘     │     ├─ Thread "cliente-B": sessão B ──┼──► RepositorioChamados
                         │     └─ Thread "cliente-C": sessão C ──┘     (dict + contador de IDs
                         │                                              protegidos por threading.Lock)
                         └─────────────────────────────────────────────┘
```

- **Uma thread por cliente.** O laço `accept()` apenas aceita a conexão e dispara
  `threading.Thread(target=_atender_cliente, daemon=True)`; **nunca** faz `join()`, então volta imediatamente
  a aceitar o próximo cliente. Um cliente lento ou parado não bloqueia os demais.
- **Estado de sessão isolado.** O usuário autenticado é uma **variável local** de `_atender_cliente`
  (uma por thread). Autenticar o cliente A não autentica o B.
- **Exclusão mútua.** O dicionário de chamados e o contador de IDs ficam dentro de `RepositorioChamados`, e
  **todo** acesso (`criar`, `listar`, `atualizar`, `remover`) ocorre dentro de `with self._lock:`
  (`threading.Lock()`). Cada operação faz "verificar + alterar" sob **uma única** aquisição do lock, o que evita a
  janela em que outra thread altera o dado entre a verificação e o uso (ex.: dois `DELETE` do mesmo ID, ou dois
  `OPEN` lendo o mesmo `_proximo_id`). Os métodos devolvem **cópias**, de modo que nenhum objeto compartilhado
  escapa da seção crítica. O `Lock` não é reentrante; nenhum método do repositório chama outro que o adquira.
- **IDs** são sequenciais, únicos e **nunca reaproveitados**, mesmo após `DELETE`.

---

## 5. Resiliência e encerramento gracioso

- **EOF:** quando `recv()` devolve `b""`, o servidor registra "EOF detectado", fecha o socket e encerra **apenas**
  a thread daquele cliente. Os demais clientes seguem normalmente.
- **Exceções de rede tratadas** (sem traceback para o usuário): `ConnectionResetError`, `BrokenPipeError`,
  `ConnectionAbortedError`, `socket.timeout`, `ConnectionRefusedError` (cliente), `socket.gaierror` e `OSError`.
- **Mensagens inválidas** (JSON malformado, mensagem vazia, tipo errado) geram `400` e a sessão continua.
  Mensagem truncada ou tamanho absurdo encerram só aquela sessão.
- **Descritores:** todo socket é fechado em bloco `finally` (sessão no servidor, socket de escuta, conexão do
  cliente), inclusive em erro.
- **Ctrl+C:** tratado no servidor e no cliente. O `accept()` usa timeout de 1 s para que o Ctrl+C seja atendido
  também no Windows; ao encerrar, o servidor fecha o socket de escuta e as conexões abertas.
- **Inatividade:** sessões sem tráfego por mais de `--timeout-ocioso` segundos (padrão 300) são encerradas.
  O cliente espera no máximo `--timeout` segundos (padrão 10) por uma resposta.

---

## 6. Decisões de projeto

- **Framing por prefixo de tamanho** (não por `\n`): o payload pode conter qualquer caractere (inclusive `\n`
  dentro de um texto) sem precisar de escape, e a leitura é determinística.
- **Credenciais incorretas em `AUTH` → `401`.** O enunciado define `401` para comandos sem `AUTH`; para senha
  errada foi adotado o mesmo código (semântica "não autorizado"), sem alterar a sessão anterior.
- **Persistência em arquivo JSON:** é opcional no enunciado e **não foi implementada**; os chamados vivem em memória
  enquanto o servidor estiver rodando.
- **Senhas em texto no código-fonte:** aceitável apenas para fins didáticos; a comparação usa
  `hmac.compare_digest` e o servidor **nunca registra senhas** em log.

---

## 7. Conteúdo do pacote

```text
A4_Redes_Sobrenome_Nome.zip
├── servidor.py             servidor TCP concorrente
├── cliente.py              cliente interativo
├── README.md               este arquivo
└── evidencias_execucao.txt saída dos terminais: servidor + 2 clientes simultâneos, todos os comandos e erros 400/401/404
```
