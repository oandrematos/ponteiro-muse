# Ponteiro (Muse) 🖱️✨

Ponteiro de mouse leve para `andre-pcz` (ZorinOS / X11) com **glow configurável** ao redor do cursor e **movimentação humanizada** (curva de Bézier cúbica + aceleração/desaceleração suave + micro-jitter), projetado para ser comandado remotamente pelo **Muse** via SSH.

## Arquivos do Projeto
- `overlay.py`: Daemon leve em GTK3 + Cairo que desenha um glow radial transparente e *click-through* seguindo o cursor.
- `ponteiro.py`: CLI principal (`ponteiro` em `~/.local/bin/ponteiro`) com trajetória humanizada e controle completo de mouse/teclado.
- Configuração persistente: `~/.config/ponteiro-muse/config.json`

## Iniciar / Parar / Status
```bash
ponteiro start      # Inicia o overlay com glow em background
ponteiro stop       # Para o overlay
ponteiro status     # Mostra estado, cor do glow e posição atual (aceita --json)
```

## Trocar a Cor do Glow
Aceita código hex (`#RRGGBB`) ou nomes (`cyan`, `purple`, `magenta`, `pink`, `gold`, `yellow`, `green`, `red`, `blue`, `orange`, `white`). Atualiza ao vivo sem reiniciar:
```bash
ponteiro color "#00E5FF"
ponteiro color purple
```

## Comandos para o Muse (via SSH)
O comando `ponteiro` define `DISPLAY=:0` automaticamente caso não esteja definido na sessão SSH.

```bash
# Consultar posição atual
ponteiro pos
ponteiro pos --json

# Mover com trajetória natural humana
ponteiro move 960 540
ponteiro move 960 540 --duration 0.6

# Cliques (opcionais: --at X Y para mover antes de clicar)
ponteiro click
ponteiro click --at 500 300
ponteiro double-click --at 500 300
ponteiro right-click --at 500 300

# Rolar (up, down, left, right)
ponteiro scroll down 5
ponteiro scroll up 3

# Arrastar de (x1, y1) até (x2, y2)
ponteiro drag 200 200 600 400

# Digitar texto e pressionar teclas/atalhos
ponteiro type "Olá, André!"
ponteiro key Return
ponteiro key ctrl+c

# Ver a tela silenciosamente (sem flash, sem som, sem janela)
ponteiro shot                                             # Tela inteira -> /tmp/muse-screen.png
ponteiro shot /tmp/regiao.jpg --region 700 300 400 300 --format jpeg --quality 80 --json
```
