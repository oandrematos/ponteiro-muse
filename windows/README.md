# Ponteiro (Muse) — Versão Windows (Prime-PC)

Versão nativa em C#/.NET Framework 4.x (zero dependências externas) do ponteiro virtual do Muse para Windows (`cue-prime-pc`, usuário `Contab`).

## Arquivos
- `Overlay.cs` → compila para `ponteiro-overlay.exe` (janela *layered* transparente, *click-through*, bolinha central + anel fino + glow discreto configurável, escutando em `127.0.0.1:47831`).
- `Ponteiro.cs` → compila para `ponteiro.exe` (CLI completo: `start`, `stop`, `status`, `color`, `pos`, `move`, `click`, `double-click`, `right-click`, `scroll`, `drag`, `type`, `key`, `shot`).

## Compilação no Windows
```powershell
$dir = "C:\PonteiroMuse"
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $csc /nologo /target:winexe /out:"$dir\ponteiro-overlay.exe" /r:System.Drawing.dll /r:System.Windows.Forms.dll "$dir\Overlay.cs"
& $csc /nologo /target:exe /out:"$dir\ponteiro.exe" /r:System.Drawing.dll /r:System.Windows.Forms.dll "$dir\Ponteiro.cs"
```

## Uso Remoto pelo Muse (via WinRM)
Como o WinRM roda na Session 0, o `ponteiro-overlay.exe` deve ser iniciado na sessão interativa do usuário `Contab` (via Tarefa Agendada `PonteiroMuse` com `/IT` ou `ONLOGON`). Depois disso, o `ponteiro.exe` chamado via WinRM controla o overlay normalmente via `127.0.0.1:47831`:
```powershell
C:\PonteiroMuse\ponteiro.exe status --json
C:\PonteiroMuse\ponteiro.exe move 800 450
C:\PonteiroMuse\ponteiro.exe click
C:\PonteiroMuse\ponteiro.exe shot C:\PonteiroMuse\screen.jpg --region 700 350 300 300 --json
```
