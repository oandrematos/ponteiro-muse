# PLANO.md — Ponteiro (Muse) 🖱️✨ | Onda 2 (D3, D5, D7)

> **Status:** Aguardando aprovação do Diretor André Lucas 👑 (somente planejamento — nenhuma implementação iniciada).  
> **Escopo:** `andre-pcz` (Linux X11) e `Prime-PC` (Windows).  
> **Fora de escopo:** D1, D2, D4 complexo, D6.

---

## Fase 1 (Prioridade Alta) — D5: Guardrails, Override Humano e Kill-Switch

Garantir que o Ponteiro nunca dispute o controle com o usuário humano nem execute ações destrutivas silenciosamente.

- [x] **1.1. Override humano imediato (detecção de movimento físico)**
  - Monitorar `system_cursor` antes/durante cada comando `move`, `click`, `drag` e `scroll` (e em janela curta de polling no daemon).
  - Se o cursor físico do André se mover acima de um limiar (ex.: `> 8px`) durante ou imediatamente antes de uma ação do Muse, abortar a trajetória/ação em curso e ativar *cooldown* automático (padrão `10s`, configurável).
  - **Critério de aceitação / validação:** Mover o mouse físico durante um `ponteiro move` longo interrompe o trajeto em `< 50ms`, retorna código de saída específico (`override_active`) e registra o evento no log.

- [x] **1.2. Kill-switch instantâneo (`ponteiro lock` / `ponteiro unlock` + arquivo-trava)**
  - Adicionar arquivo de trava local (`~/.config/ponteiro-muse/locked` no Linux; `%APPDATA%\ponteiro-muse\locked` no Windows) e comando `ponteiro lock` / `ponteiro unlock` (ou atalho global opcional).
  - Enquanto travado, qualquer comando de ação (`move`, `click`, `drag`, `type`, `key`, `scroll`) é recusado imediatamente sem tocar na tela; apenas `status`, `pos` e `unlock` respondem.
  - **Critério de aceitação / validação:** Com `ponteiro lock` ativo, `ponteiro click` e `ponteiro type` retornam erro explícito (`blocked: locked`) com exit code != 0 e zero eventos enviados ao X11/Win32.

- [x] **1.3. Bloqueio / confirmação para ações sensíveis e rate-limit**
  - Bloquear por padrão combinações de teclas destrutivas/sistema (`ctrl+alt+del`, `alt+F4`, `super+l`, `ctrl+alt+backspace`, `win+r` etc.) e textos/comandos acima de limite de taxa (`rate_limit`, ex.: máx. 20 ações/segundo), exigindo flag explícita `--confirm` (ou lista `allow_sensitive` desativada por padrão no `config.json`).
  - **Critério de aceitação / validação:** Executar `ponteiro key alt+F4` sem `--confirm` é bloqueado e logado como `guardrail_blocked`; com `--confirm` (se permitido na política), executa e registra auditoria.

---

## Fase 2 (Prioridade Média) — D3: Escopo Mínimo e Limites Explícitos de Área/Janela

Restringir onde e o que o Ponteiro pode acionar na interface com o Muse.

- [x] **2.1. Política de área permitida (`allowed_bounds`) e janelas bloqueadas**
  - Adicionar ao `config.json` (Linux e Windows) os campos opcionais:
    - `allowed_bounds`: `{x, y, w, h}` (clampa ou bloqueia `move`/`click`/`drag` fora da área autorizada).
    - `blocked_titles` / `allowed_apps`: lista de títulos de janela bloqueados por padrão (ex.: gerenciadores de senha, terminal root, configurações críticas) verificada via título da janela sob `(mx, my)` antes de clicar/digitar.
  - **Critério de aceitação / validação:** Tentar `ponteiro move` fora de `allowed_bounds` ou `ponteiro click` sobre janela cujo título case com `blocked_titles` falha com `scope_denied` antes de enviar qualquer evento.

- [x] **2.2. Privilégios mínimos e separação de comandos leitura vs. escrita**
  - Garantir que o daemon/overlay rode estritamente com privilégios de usuário comum (remover `/RL HIGHEST` da Tarefa Agendada `PonteiroMuse` no Windows se não for necessário para janelas normais, mantendo apenas privilégio padrão de `Contab`).
  - Adicionar flag/perfil `--readonly` (ou modo `read_only: true` no config) permitindo apenas `status`, `pos` e `shot`.
  - **Critério de aceitação / validação:** Em modo `read_only`, `status`/`pos`/`shot` funcionam normalmente e qualquer ação de input retorna `scope_denied`.

---

## Fase 3 (Prioridade Média) — D7: Observabilidade Estruturada e Evals de Regressão

Garantir rastreabilidade completa das ações do Muse e validação automática antes/depois de atualizações OTA.

- [x] **3.1. Log estruturado JSONL de todas as ações (`actions.jsonl`)**
  - Registrar cada comando executado ou bloqueado em `~/.config/ponteiro-muse/actions.jsonl` (Linux) e `%APPDATA%\ponteiro-muse\actions.jsonl` (Windows) com rotação automática (ex.: máx. 5 MB):
    - Campos: `ts` (ISO-8601), `host`, `os`, `version`, `cmd`, `args` (com `type` mascarado por padrão para não vazar senhas), `muse_pos`, `system_cursor`, `outcome` (`ok` | `blocked` | `override` | `error`), `reason`, `duration_ms`.
  - Adicionar `ponteiro logs [--tail N] [--json]` para consulta rápida.
  - **Critério de aceitação / validação:** Executar sequência `move`, `click`, `type "teste"` (mascarado no log) e ação bloqueada gera 4 entradas JSON válidas em `actions.jsonl` sem expor o texto digitado em claro.

- [x] **3.2. Suíte de Evals e testes de regressão automatizados (`tests/eval_ponteiro.py`)**
  - Criar suíte executável localmente e antes de cada release OTA cobrindo:
    1. Movimento humanizado até alvo `(x, y)` com precisão final exata.
    2. Clique sem deslocar `system_cursor` (`system_cursor` antes == depois).
    3. Auto-hide após 15s e `status` sem acordar o overlay.
    4. Guardrails D5 (bloqueio de `alt+F4`, `ponteiro lock`, override humano).
    5. Escopo D3 (`allowed_bounds` e modo `read_only`).
    6. Integridade OTA (`releases/latest` + verificação de asset e `VERSION`).
  - **Critério de aceitação / validação:** `python3 tests/eval_ponteiro.py` executa todos os cenários e retorna `PASS` (exit code `0`) antes da publicação de qualquer nova tag/release.
