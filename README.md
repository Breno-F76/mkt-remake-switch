<p align="center">
  <img src="assets/mkt_logo_1024.jpg" alt="Mortal Kombat Trilogy Remake - Nintendo Switch" width="280"/>
</p>

<h1 align="center">Mortal Kombat Trilogy Remake — Nintendo Switch Port</h1>

<p align="center">
  Port nativo para <strong>Nintendo Switch (Horizon OS / Atmosphère)</strong> do fan-game <em>Mortal Kombat Trilogy Remake</em>, rodando em 60 FPS com decodificação WebP/PNG nativa em C (ARM64 NEON), streaming de sprites com LRU em GPU, controles e ícones adaptados para Joy-Con / Pro Controller, teclado nativo do Switch (<code>swkbd</code>) e suporte a Online/Netplay com Rollback.
</p>

---

## Créditos

- **Criador do Port para Nintendo Switch:** **Breno**
- **Projeto Original (PC):** Créditos totais ao criador e equipe do **[Mortal Kombat Trilogy Remake](https://mktr.dojopvp.com/)** pela arte, personagens, cenários, áudio e roteiros originais do jogo.
- **Engine e Bibliotecas Open-Source:**
  - [Ikemen GO v1.0.0](https://github.com/ikemen-engine/Ikemen-GO) (MIT)
  - [Ikemen NX](https://github.com/juanp9180-cmyk/ikemen-nx) (base de port Horizon OS / Go 1.27 + `libnx`)
  - [devkitPro / devkitA64 / libnx / switch-ffmpeg / switch-sdl2](https://devkitpro.org/)
  - **FFmpeg** (`libavcodec` — LGPL/GPLv2+) & **libpng16**

> **Aviso:** Este repositório contém **apenas o código-fonte do port, patches da engine, scripts de otimização/atualização, ícones do Switch e documentação**. Os arquivos originais do jogo (personagens, cenários, músicas e vídeos) devem ser obtidos no site oficial [mktr.dojopvp.com](https://mktr.dojopvp.com/).

---

## Principais Recursos do Port para Switch

- **Engine nativa Horizon OS (`.nro`)** com OpenGL ES 3.2 (720p portátil / 1080p Dock).
- **Decodificador WebP + PNG8/PNG32 em C nativo (`ikemen-nx/horizon/webp_ff.c`)** com alpha pré-multiplicado exato e upload direto para a GPU sem gerar lixo no heap do Go.
- **Streaming de sprites SFFv2 sob demanda** (`fmt = 10, 11, 12, 13`) com cache LRU limitado (`640 MiB / 2200 texturas`) e ajuste de memória para os 4 GB compartilhados do Switch.
- **Áudio limpo sem chiado:** limiter suave (`tanh`) em `audio_sdl.go`, fila SDL2 de 3 buffers (~139 ms) e resample otimizado.
- **Controles e ícones Nintendo Switch:**
  - Nomes físicos reais (`A`, `B`, `X`, `Y`, `L`, `R`, `ZL`, `ZR`, `+`, `-`) e suporte simultâneo a **D-Pad + Analógico Esquerdo**.
  - **16 ícones estilizados de Joy-Con / Pro Controller** injetados em `data/glyphs_mk.sff` para a Lista de Golpes (`MOVES`).
- **Vídeos de Bio/Intro em tela cheia** com suporte nativo a `end.videoend = 1` no `storyboard.go`.
- **Online / Netplay (Rollback + Delay):** sockets BSD inicializados no boot (`socketInitializeDefault`) + **teclado virtual nativo do Switch (`swkbd`)** integrado para digitar IP, Porta, Nome do Host e códigos do *The Vault*.
- **Pipeline incremental de atualizações + `overrides/`:** atualize acompanhando novas versões de PC sem perder nenhuma correção manual do Switch.

---

## Controles Padrão no Nintendo Switch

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

*(Todos os botões podem ser remapeados dentro do jogo em `OPÇÕES → CONTROLE SWITCH`.)*

---

## Como Atualizar (Acompanhando o Projeto Original + Overrides)

1. Baixe a versão nova do jogo de PC em [mktr.dojopvp.com](https://mktr.dojopvp.com/) e extraia ao lado do projeto (ex.: `MKT_Remake_2027.xx/`).
2. Coloque qualquer correção manual sua na pasta [`overrides/`](overrides/README.txt) (ela sempre tem prioridade máxima).
3. Execute o atualizador incremental:

```bash
# Otimiza apenas arquivos novos/modificados, reaplica os patches Switch + overrides/ e envia por FTP:
python scripts/update_switch_port.py --src "MKT_Remake_2027.xx" --ftp 192.168.18.8

# Apenas enviar uma correção rápida colocada em overrides/:
python scripts/update_switch_port.py --overrides-only --ftp 192.168.18.8

# Exportar pacote .zip leve de patch para GitHub Releases:
python scripts/update_switch_port.py --export-patch dist/mkt_remake_switch_patch.zip
```

---

## Empacotando em `.NSP` / `.NSZ` (Instalador Direto na Tela Inicial)

Para instalar o jogo diretamente como ícone na Home do Switch (com a logo atualizada e sem precisar abrir o Homebrew Menu), use o **[NSP Auto Installer Maker v2.9](https://github.com/CNX17/NSP-Auto-Installer-Maker/releases)** (já baixado em `tools/NSP_Auto_Installer_Maker/` no ambiente local):

1. Abra `NSP_Auto_Installer_Maker_v2.9.exe`.
2. Selecione o seu arquivo `prod.keys` (extraído do próprio Switch via Lockpick_RCM).
3. Configure os campos:
   - **Title Name:** `Mortal Kombat Trilogy Remake`
   - **Author / Publisher:** `Breno`
   - **Version:** `1.0.0`
   - **Icon:** `assets/mkt_icon_256.jpg` (ou `assets/mkt_logo_1024.jpg`)
   - **NRO:** `build_switch/switch/mkt_remake/mkt_remake.nro`
   - **Attached Folder (SD):** `build_switch/switch/mkt_remake` → destino `/switch/mkt_remake`
4. Marque **Build NSZ** (opcional, para comprimir ainda mais o instalador) e clique em **Build**.
5. Instale o `.nsp`/`.nsz` gerado via DBI / Sphaira / Awoo / Tinfoil. *(Na v2.9, reinstalar um NSP mais novo sobrescreve automaticamente o `.nro` e os arquivos atualizados no cartão SD!)*

> **Importante:** Sempre execute em modo **Full RAM** (pelo ícone NSP na Home ou segurando `R` ao abrir um jogo instalado no Atmosphère). O modo Applet (Álbum) não possui RAM suficiente.

---

## Como Jogar Online (Netplay)

1. Certifique-se de que ambos os Nintendo Switch estão com a **mesma versão** do port (mesmos arquivos `.st/.cns/.air/.def`) e com **DNS MITM / Exosphere** ativos no Atmosphère.
2. No menu principal, vá em **`VERSUS → ONLINE`**:
   - **Host:** escolha **`HOST`** (porta padrão `7500` TCP/UDP) e passe seu IP local (LAN) ou IP público (Internet, com porta `7500` aberta no roteador) para o amigo.
   - **Convidado:** escolha **`JOIN → NOVO ENDEREÇO`**. O **teclado virtual nativo do Switch (`swkbd`)** abrirá automaticamente para você digitar o nome e o IP do host!
3. Ajuste o *Atraso do Rollback* em `OPÇÕES → OPÇÕES ONLINE` conforme o ping (`1–2` para LAN / mesma cidade, `3–4` para distância maior).

---

## Como Compilar o `.nro` do Zero

Requisitos: Windows (MSYS2) ou Linux com **devkitPro (`devkitA64`, `libnx`, `switch-sdl2`, `switch-ffmpeg`, `switch-mesa`, `switch-libpng`)**.

```bash
cd ikemen-nx
./setup.sh        # compila Go 1.27 patched + deps (apenas na 1a vez)
./build_mkt.sh    # gera out/mkt_remake.nro (v1.0.0, Author: Breno)
```
