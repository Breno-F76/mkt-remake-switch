<p align="center">
  <img src="assets/mkt_logo_1024.jpg" alt="Mortal Kombat Trilogy Remake - Nintendo Switch" width="280"/>
</p>

<h1 align="center">Mortal Kombat Trilogy Remake — Nintendo Switch</h1>

<p align="center">
  Port nativo para <strong>Nintendo Switch (Horizon OS / Atmosphère)</strong> do fan-game <em>Mortal Kombat Trilogy Remake</em>, rodando em 60 FPS com controles e ícones adaptados para Joy-Con / Pro Controller, teclado nativo do Switch, atualizações automáticas pelo console e suporte a Online/Netplay com Rollback.
</p>

---

## Créditos

- **Criador do Port para Nintendo Switch:** **Breno**
- **Projeto Original (PC):** Créditos totais ao criador e equipe do **[Mortal Kombat Trilogy Remake](https://mktr.dojopvp.com/)** pela arte, lutadores, cenários, áudio e scripts originais.
- **Engine & Open-Source:**
  - [Ikemen GO v1.0.0](https://github.com/ikemen-engine/Ikemen-GO) (MIT)
  - [Ikemen NX](https://github.com/juanp9180-cmyk/ikemen-nx)
  - [devkitPro / libnx / switch-ffmpeg / switch-sdl2](https://devkitpro.org/)
  - **FFmpeg** (`libavcodec` — LGPL/GPLv2+) & **libpng16**

---

## Recursos do Port para Nintendo Switch

- **60 FPS nativo no Horizon OS** (720p Portátil / 1080p Dock) com decodificação WebP e PNG em C nativo (ARM64) e streaming de sprites otimizado para os 4 GB de RAM do Switch.
- **Áudio limpo sem distorção**, com limiter suave integrado.
- **Controles e ícones Nintendo Switch:**
  - Nomes físicos reais (`A`, `B`, `X`, `Y`, `L`, `R`, `ZL`, `ZR`, `+`, `-`) e suporte simultâneo a **D-Pad e Analógico Esquerdo**.
  - **Ícones de Joy-Con / Pro Controller** na Lista de Golpes (`Pause → MOVES`).
- **Vídeos de Intro / Bio em tela cheia** antes da Torre.
- **Atualização direta pelo Switch (Wi-Fi):** quando houver uma nova versão ou correção disponível, o próprio jogo avisa na inicialização e baixa/aplica o patch automaticamente.
- **Online / Netplay (Rollback + Delay):** com **teclado virtual nativo do Switch** para digitar IP, Porta e Nome do Host.

---

## Como Instalar no Nintendo Switch

1. Baixe o pacote **`.NSP` / `.NSZ`** disponibilizado nos Releases / Google Drive.
2. Instale no Switch usando **DBI**, **Sphaira**, **Awoo Installer** ou **Tinfoil**.
3. Abra o ícone **Mortal Kombat Trilogy Remake** diretamente na Tela Inicial do Switch.

> **Importante:** O jogo precisa rodar em modo **Full RAM** (pelo ícone instalado na Tela Inicial ou segurando `R` ao abrir um jogo no Atmosphère). Não execute pelo Álbum (modo Applet).

---

## Atualizações pelo Próprio Switch

Sempre que sair uma atualização (novos lutadores, correções ou melhorias de desempenho):
1. Com o Switch conectado ao Wi-Fi (usando **DNS MITM / Exosphere**), abra o jogo normalmente.
2. Quando aparecer a tela de atualização disponível, pressione **`A`** para baixar e instalar automaticamente.
3. Ao concluir, pressione **`+`** e abra o jogo novamente já atualizado!

---

## Controles no Nintendo Switch

| Botão Switch | Na Luta | Nos Menus |
| :---: | :--- | :--- |
| **D-Pad / Analógico Esq.** | Movimentação | Navegar |
| **`A`** *(Direita)* | **LP** (Soco Baixo) | **Confirmar** |
| **`B`** *(Baixo)* | **LK** (Chute Baixo) | **Voltar / Cancelar** |
| **`Y`** *(Esquerda)* | **HP** (Soco Alto) | — |
| **`X`** *(Cima)* | **HK** (Chute Alto) | — |
| **`ZR`** | **BL** (Defesa) | — |
| **`ZL`** | **RN** (Correr) | — |
| **`L`** | **TAG** (Troca) | — |
| **`+`** | **Start / Pause** | **Confirmar / Pausar** |
| **`-`** | **Menu** | **Voltar** |

*(Todos os botões podem ser personalizados em `OPÇÕES → CONTROLE SWITCH`.)*

---

## Como Jogar Online (Netplay)

1. Ambos os Nintendo Switch devem estar na **mesma versão** do jogo e com **DNS MITM / Exosphere** ativos no Atmosphère.
2. No menu principal, acesse **`VERSUS → ONLINE`**:
   - **Criar sala (`HOST`):** escolhe `HOST` (porta padrão `7500` TCP/UDP) e informa o IP ao amigo.
   - **Entrar (`JOIN → NOVO ENDEREÇO`):** o **teclado virtual do Switch** abrirá automaticamente para digitar o nome e o IP do host.
3. Em `OPÇÕES → OPÇÕES ONLINE`, ajuste o **Atraso do Rollback** conforme a conexão (`1–2` para LAN / mesma cidade, `3–4` para distância maior).
