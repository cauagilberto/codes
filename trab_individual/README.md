# Projeto Prático A4 — Sistema `HelpDesk-TCP`

- **Aluno(a):** `Cauã Gilberto Paiva Lainha`
- **Matrícula:** `20232bsi0093`
- **Disciplina:** Redes de Computadores (BSI — Ifes Serra)

---

## 1. Como Executar o Projeto

### Iniciar o Servidor
```bash
python3 servidor.py --host 127.0.0.1 --port 9090
```
Padrões: `127.0.0.1` e `9090`. Encerre com **Ctrl+C**.

### Iniciar o Cliente Interativo
```bash
python3 cliente.py --host 127.0.0.1 --port 9090
```
O cliente mostra um menu numerado (1 Autenticar, 2 Abrir chamado, 3 Listar, 4 Consultar, 5 Atualizar/Fechar/Remover,
6 Ping, 0 Sair). Abra quantos clientes quiser, em terminais diferentes.
Usuários cadastrados: `aluno / redes2026`, `tecnico / tcpip`, `admin / ifes2026`.

### Executar Testes Automatizados e Gerar Evidências
```bash
python3 testar_local.py
```
Sobe o servidor em uma porta livre, conecta **dois clientes simultâneos** e executa todos os comandos e os erros
`400`, `401` e `404`, incluindo mensagens maiores que 64 KB. O resultado é gravado em `evidencias_execucao.txt`.

---

## 2. Arquitetura e Protocolo Implementado

Arquivos: `protocolo.py` (enquadramento e códigos de status, compartilhados), `servidor.py`, `cliente.py`
e `testar_local.py`. Apenas socket TCP (`AF_INET` + `SOCK_STREAM`) e biblioteca padrão.

1. **Enquadramento (*Framing*) sobre TCP:** o TCP entrega um fluxo contínuo de bytes; um `send()` não corresponde a
   um `recv()`. Cada mensagem é um quadro com **cabeçalho de 4 bytes** (`struct.pack("!I", n)`, inteiro sem sinal,
   *big-endian*) seguido de `n` bytes de payload JSON em UTF-8. `receber_mensagem()` lê exatamente 4 bytes, valida
   `0 < n <= 1 MiB` e lê exatamente `n` bytes. Quem faz a leitura exata é `recv_exact()`, um laço `while
   len(buffer) < num_bytes` que acumula os pedaços devolvidos por `recv()`. Se `recv()` devolve `b""` com o buffer
   vazio, é **EOF limpo** (retorna `None`); se devolve `b""` com a mensagem pela metade, é **truncamento**
   (`ErroProtocolo`). Como o laço consome sempre `n` bytes, duas mensagens coladas ou uma mensagem fragmentada em
   vários segmentos são tratadas corretamente. O envio usa `sendall()` com cabeçalho + corpo em uma única chamada.

2. **Formato das Mensagens (JSON):** um objeto JSON por quadro.

   **Requisição:** `{"comando": "<NOME>", ...campos}`. **Resposta:**
   `{"status": <código>, "status_texto": "<nome>", "mensagem": "<texto>", "dados": <opcional>}`.

   | Comando | Campos | Efeito |
   |---|---|---|
   | `AUTH` | `usuario`, `senha` | Autentica a conexão. Sem `AUTH`, só `PING` e `QUIT/SAIR` são aceitos. |
   | `OPEN` ≡ `CRIAR` | `titulo`, `prioridade` ∈ {BAIXA, MEDIA, ALTA}, `descricao` | Cria chamado (ID sequencial único, status `ABERTO`, autor e timestamp). |
   | `LIST` ≡ `LISTAR` | `filtro_status` *(opcional)* | Lista os chamados; lista vazia também é `200`. |
   | `CONSULTAR` | `id` | Devolve um chamado. |
   | `UPDATE` ≡ `ATUALIZAR` | `id`, `status` (ou `novo_status`), `resolucao` *(opcional)* | Altera o status. |
   | `FECHAR` | `id`, `resolucao` *(opcional)* | Define o status `FECHADO`. |
   | `DELETE` | `id` | Remove o chamado permanentemente. |
   | `QUIT` ≡ `SAIR` | — | Responde `200` e encerra a sessão e o socket. |
   | `PING` | — | Diagnóstico (`200 PONG`), sem exigir `AUTH`. |

   O servidor aceita **os dois vocabulários**: os nomes do enunciado em PDF (`OPEN`, `LIST`, `UPDATE`, `DELETE`,
   `QUIT`) e os do esqueleto (`CRIAR`, `LISTAR`, `CONSULTAR`, `ATUALIZAR`, `FECHAR`, `SAIR`). O menu do cliente envia
   os nomes do esqueleto; `testar_local.py` exercita os dois. Status válidos: `ABERTO`, `EM_ANDAMENTO`, `CONCLUIDO`
   e `FECHADO` (valores de enumeração aceitos sem diferenciar maiúsculas/minúsculas).

   **Gramática (EBNF):**
   ```ebnf
   quadro      = tamanho , payload ;
   tamanho     = 4 octetos (uint32, big-endian) ;          (* comprimento do payload, 1 .. 1.048.576 *)
   payload     = requisicao | resposta ;                   (* objeto JSON em UTF-8 *)
   requisicao  = "{" '"comando"' ":" nome { "," campo } "}" ;
   nome        = "AUTH" | "OPEN" | "CRIAR" | "LIST" | "LISTAR" | "CONSULTAR" | "UPDATE" | "ATUALIZAR"
               | "FECHAR" | "DELETE" | "QUIT" | "SAIR" | "PING" ;      (* case-insensitive *)
   resposta    = "{" '"status"' ":" codigo "," '"status_texto"' ":" texto ","
                     '"mensagem"' ":" texto [ "," '"dados"' ":" valor ] "}" ;
   codigo      = 200 | 201 | 400 | 401 | 404 ;
   ```

   **Códigos de status:**

   | Código | Quando |
   |---|---|
   | `200 OK` | `AUTH`, `LIST`, `CONSULTAR`, `UPDATE`, `FECHAR`, `DELETE`, `QUIT` (e `PING`) bem-sucedidos. |
   | `201 CREATED` | `OPEN`/`CRIAR` bem-sucedido; `dados` traz o chamado, incluindo o `id`. |
   | `400 BAD_REQUEST` | Comando desconhecido ou ausente; parâmetro ausente, vazio, de tipo errado ou fora do domínio (prioridade, status, id); JSON inválido; mensagem vazia. |
   | `401 UNAUTHORIZED` | Comando protegido antes de `AUTH`; `AUTH` com credenciais incorretas. |
   | `404 NOT_FOUND` | `CONSULTAR`, `UPDATE`, `FECHAR` ou `DELETE` de um `id` inexistente. |

   **Ordem de verificação:** comando existe (`400`) → autenticado? (`401`) → parâmetros válidos? (`400`) →
   chamado existe? (`404`).

3. **Concorrência e Sincronização:**
   ```text
   cliente A ──┐        ┌─ thread "cliente-A" ──┐
   cliente B ──┼─► accept() ─ thread "cliente-B" ──┼─► RepositorioChamados (dict + contador de IDs,
   cliente C ──┘   (laço, sem join)  └─ thread "cliente-C" ──┘          protegidos por threading.Lock)
   ```
   O laço `accept()` só aceita a conexão e dispara uma `threading.Thread` por cliente (`daemon=True`); nunca faz
   `join()`, portanto volta imediatamente a aceitar o próximo cliente. O usuário autenticado é uma **variável local**
   de `_atender_cliente` (uma por thread), então autenticar um cliente não autentica outro. Todo acesso ao dicionário
   de chamados e ao contador de IDs ocorre dentro de `with self._lock:` (`threading.Lock()`); cada operação faz
   "verificar + alterar" sob **uma única** aquisição do lock, e os métodos devolvem **cópias**, de modo que nenhum
   objeto compartilhado escapa da seção crítica. O `DELETE` usa o mesmo lock do repositório. Os IDs são sequenciais,
   únicos e nunca reaproveitados.

---

## 3. Resiliência e Encerramento Gracioso

- **EOF:** quando `recv()` devolve `b""`, o servidor registra "EOF detectado", fecha o socket e encerra **apenas** a
  thread daquele cliente.
- **Exceções de rede** (`ConnectionResetError`, `BrokenPipeError`, `TimeoutError/socket.timeout`,
  `ConnectionRefusedError`, `OSError`) são tratadas com mensagens amigáveis, sem traceback.
- **Quadro inválido** (JSON malformado, tamanho 0 ou acima de 1 MiB, mensagem truncada): resposta `400` e encerramento
  daquela sessão, pois o fluxo de bytes deixa de ser confiável; os demais clientes e o servidor seguem normalmente.
  Já um comando desconhecido, parâmetro ausente ou valor inválido gera `400` e a sessão **continua**.
- **Descritores:** sockets fechados em `finally` (sessão no servidor, socket de escuta, conexão do cliente).
- **Ctrl+C:** tratado no servidor e no cliente. O `accept()` usa timeout de 1 s para que o Ctrl+C seja atendido
  também no Windows. Sessões sem tráfego por 5 minutos são encerradas.

## 4. Decisões de projeto

- **Dois vocabulários de comandos:** o enunciado em PDF define `OPEN/LIST/UPDATE/DELETE/QUIT` e o esqueleto define
  `CRIAR/LISTAR/CONSULTAR/ATUALIZAR/FECHAR/SAIR`. O roteador aceita ambos, evitando ambiguidade na avaliação.
- **`AUTH` com credencial incorreta → `401`** (o enunciado só define `401` para comandos sem `AUTH`).
- **Persistência em arquivo JSON:** opcional no enunciado, **não implementada**; os chamados ficam em memória.
- **Senhas** ficam no código apenas para fins didáticos e nunca são registradas em log.