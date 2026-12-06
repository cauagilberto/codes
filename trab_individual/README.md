# Projeto Prático A4 — Sistema `HelpDesk-TCP`

- **Aluno(a):** `<Preencha seu nome completo>`
- **Matrícula:** `<Preencha sua matrícula>`
- **Disciplina:** Redes de Computadores (BSI — Ifes Serra)

---

## 1. Como Executar o Projeto

### Iniciar o Servidor
```bash
python3 servidor.py --host 127.0.0.1 --port 9090
```

### Iniciar o Cliente Interativo
```bash
python3 cliente.py --host 127.0.0.1 --port 9090
```

### Executar Testes Automatizados e Gerar Evidências
```bash
python3 testar_local.py
```

---

## 2. Arquitetura e Protocolo Implementado

Descreva brevemente abaixo como você estruturou:
1. **Enquadramento (*Framing*) sobre TCP:** (explique o uso do cabeçalho de 4 bytes `!I` e da leitura em laço `recv_exact`).
2. **Formato das Mensagens (JSON):** (liste os campos de requisição e resposta e os códigos de estado `200`, `201`, `400`, `401`, `404`).
3. **Concorrência e Sincronização:** (explique o uso de `threading.Thread` por cliente e `threading.Lock` no repositório).
