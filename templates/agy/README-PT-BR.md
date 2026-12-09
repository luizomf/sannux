# agy

[Antigravity CLI (agy)](https://antigravity.google/product/antigravity-cli) rodando em um
contêiner Docker `debian-slim`.

Este template é propositalmente simples: configure um workspace persistente e
uma agent home persistente, autentique o Antigravity uma vez, e depois escolha se
cada run será interativo, one-shot persistente ou one-shot efêmero.

## Example Vídeo (PT-BR 🇧🇷)

Example using `codex-ollama` (in Brazilian Portuguese).

[![Agentes de IA Seguros no Docker](https://i3.ytimg.com/vi/wqe0VU5L5aU/maxresdefault.jpg)](https://youtu.be/wqe0VU5L5aU)

- [youtu.be/wqe0VU5L5aU](https://youtu.be/wqe0VU5L5aU)

## O que este template entrega

- `Dockerfile`: Antigravity CLI mais ferramentas comuns de desenvolvimento Linux.
- `compose.yml`: monta seu projeto em `/workspace` e a agent home em
  `/home/agent`.
- `setup-host.sh`: cria as pastas no host, escreve defaults seguros no `.env` e
  prepara `${AGENT_HOME_PATH}/.gemini/antigravity-cli`.

A imagem instala o Antigravity CLI em `/usr/local/bin` durante o build usando o
instalador oficial https://antigravity.google/cli/install.sh com
`--dir /usr/local/bin`. O instalador verifica o SHA512 da versão atual.
Homes novas não precisam de download em runtime; uma instalação intencional em
`~/.local/bin/agy` ainda pode ter precedência sobre o binário da imagem. O
entrypoint avisa no stderr quando isso acontece, porque rebuilds nunca
substituem essa cópia. O binário da imagem não se auto-atualiza
(`/usr/local/bin` é somente leitura para `agent`); uma cópia na home costuma vir
de versões antigas do template, que instalavam o agy na home na primeira run.
Remova-a para voltar ao binário da imagem.

## Setup

Copie o arquivo de ambiente:

```bash
install -m 0600 .env.example .env
```

Idealmente, edite estes valores para deixar o workspace e a agent home
explícitos:

```env
WORKSPACE_PATH=/path/to/workspaces/my-project
AGENT_HOME_PATH=/path/to/agent-homes/agy
```

Se `WORKSPACE_PATH` e `AGENT_HOME_PATH` ficarem vazios, o `setup-host.sh` usa
este fallback:

```txt
~/sannux-data/workspaces/agy
~/sannux-data/agent-homes/agy
```

Crie as pastas no host e preencha valores faltando no `.env`:

```bash
./setup-host.sh
```

Inicie e teste a TUI uma vez:

```bash
docker compose run --rm agent
```

A partir da raiz do repositório, o mesmo fluxo é:

```bash
just setup agy
just run agy
```

## Cenários

### 1. Template

O template é o ambiente específico do harness: `agy` significa Antigravity CLI
rodando com workspace próprio e agent home isolada.

Outros templates seguem a mesma ideia para outros harnesses, como Codex, Claude,
Hermes, Pi ou opencode.

### 2. Config inicial persistente

`.env` mais `setup-host.sh` criam a primeira agent home funcional.

Autentique o Antigravity com uma destas opções:

- `GEMINI_API_KEY` no `.env`;
- OAuth do Google na TUI do Antigravity;
- valores de Vertex AI, como `GOOGLE_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI=true`
  e `GOOGLE_CLOUD_PROJECT`.

O Antigravity guarda settings da CLI em
`/home/agent/.gemini/antigravity-cli/settings.json` e pode usar outros arquivos
em `/home/agent/.gemini/`. Isso pode incluir credenciais OAuth, settings,
trusted folders, registro de projetos, sessões, histórico, tokens OAuth de MCP,
policies, extensions, skills, cache e outros estados de runtime. Trate isso
como privado.

### 3. Execução TUI persistente

Use isto para trabalho interativo normal:

```bash
docker compose run --rm agent
```

A partir da raiz do repositório:

```bash
just run agy
```

Esse run fica ativo até você sair da TUI. Ele usa o workspace persistente e a
agent home persistente do `.env`.

### 4. Execução daemon persistente

Este template não fornece um serviço daemon do Antigravity.

O Antigravity CLI roda como TUI interativa ou como comando one-shot. Se uma versão
futura do Antigravity CLI adicionar um modo daemon/server estável, adicione isso como
um serviço explícito de Compose profile e documente portas, logs e shutdown
aqui.

### 5. One-shot com home persistente

Use isto quando compartilhar a mesma agent home for aceitável:

```bash
docker compose run --rm agent -p "summarize the mounted project"
```

A partir da raiz do repositório:

```bash
just run agy -p "summarize the mounted project"
```

O Antigravity CLI informa `-p` / `--print` como modo headless não-interativo.

Importante: o stdin é anexado ao prompt do `-p`. Use uma única fonte de prompt
para automação normal. Combine stdin e `-p` apenas quando você quiser
intencionalmente os dois textos no mesmo pedido.

Por exemplo, este prompt somente leitura roda sem TTY:

```bash
docker compose run --rm -T agent \
  -p "Summarize the mounted project."
```

Para tarefas de escrita, deixe o modo de aprovação explícito. Em runs one-shot
não-interativos, não peça para o Antigravity editar arquivos sem
`--dangerously-skip-permissions`; ele pode passar bastante tempo tentando editar
e só depois informar que não tinha aprovação para continuar.

```bash
docker compose run --rm -T agent \
  --dangerously-skip-permissions \
  -p "Create /workspace/iso_date.txt with the current date in ISO 8601 format."
```

E isto envia contexto extra intencionalmente pelo stdin:

```bash
printf '%s\n' "You are running inside a Docker container." | \
  docker compose run --rm -T agent \
    --dangerously-skip-permissions \
    -p "Report the OS and create /workspace/iso_date.txt with the current date."
```

Isso é simples, mas o run pode ler e escrever o `AGENT_HOME_PATH` persistente
inteiro: auth, settings, trusted folders, sessões, cache, logs, histórico, MCP
config, policies, extensions, skills e estado de runtime.

Use `-p` / `--print` para checks one-shot somente leitura:

```bash
docker compose run --rm -T agent \
  -p "summarize the mounted project"
```

Use `--dangerously-skip-permissions` apenas em runs onde você aceita edições e
comandos shell automáticos dentro do workspace montado.

### 6. One-shot com home efêmera

Use isto quando quiser uma `/home/agent` nova para um comando.

Com uma API key no `.env`, uma home temporária vazia já basta:

```bash
template_dir=/path/to/sannux/templates/agy
tmp_workspace=/path/to/tmp/workspace-1
tmp_home="$(mktemp -d)"
trap 'rm -rf "$tmp_home"' EXIT

mkdir -p "$tmp_workspace"

docker compose --project-directory "$template_dir" run \
  -v "$tmp_workspace:/workspace" \
  -v "$tmp_home:/home/agent" \
  --rm -T agent \
  --dangerously-skip-permissions \
  -p "Create /workspace/test.txt with the current date in ISO 8601 format."
```

Se você depende de login OAuth, servidores MCP, extensions, skills ou outro
estado do Antigravity vindo da home persistente, copie só o estado que você aceita
expor para esse run:

```bash
persistent_home=/path/to/agent-homes/agy
test -d "$persistent_home/.gemini/antigravity-cli"
cp -R "$persistent_home/.gemini" "$tmp_home/.gemini"
```

Aviso curto: Docker `-v` pode criar pastas inexistentes no host. Crie e
inspecione as pastas você mesmo quando o caminho importar.

Outro aviso: `.gemini` pode conter auth real, trusted folders, tokens OAuth de
MCP, settings, registro de projetos, histórico, policies, extensions, skills,
cache ou outro estado privado. Copie isso apenas para runs onde você aceita
expor esse estado.

## Portas de preview

O serviço regular `agent` não publica portas fixas no host por padrão. Se o
Antigravity subir um app dentro de um run, publique só a porta necessária naquele
comando:

```bash
docker compose run --rm -p 127.0.0.1:3001:3000 agent
```

Isso mapeia a porta `3001` do host para a porta `3000` do contêiner naquela
sessão. Faça o app dentro do contêiner escutar em `0.0.0.0`. Em uma VPS, exponha
`0.0.0.0:PORTA_HOST:PORTA_CONTAINER` apenas quando você realmente quiser acesso
público.

## O que vem dentro

- Base `debian trixie-slim` fixada por digest.
- Node.js LTS atual para workflows de projeto.
- Antigravity CLI atual instalado no build da imagem pelo instalador oficial.
- Python 3 + pip + venv, para o agente conseguir abrir tarefas em Python.
- `build-essential` para projetos com dependências nativas.
- Utilitários de CLI: `git`, `rg`, `fd`, `jq`, `fzf`, `bat`, `tree`, `less`,
  `tmux`.
- Usuário não-root `agent`, com UID/GID alinhados ao host via build args.

## O que não montar

Não monte sem pensar:

- seu diretório home real;
- chaves SSH;
- credenciais de cloud;
- tokens de gerenciadores de pacote;
- configuração global de Git ou GitHub;
- o socket do Docker.

Monte a pasta do projeto que o Antigravity deve editar, e monte apenas os dados do
Antigravity que você aceita expor para aquele run.

## Personalização

Edite `Dockerfile` e `compose.yml` diretamente. Adicione ferramentas que você
usa, ative flags de segurança mais rígidas (`read_only: true`,
`cap_drop: [ALL]`, `seccomp` customizado) ou troque a imagem base. Depois de
mudar o `Dockerfile`, rode:

```bash
docker compose build --no-cache --pull
```

## Atualização das ferramentas

Somente a base Debian fica fixada. Ferramentas seguem stable/latest do upstream;
Node.js segue o LTS atual e npm segue latest.
Use `just rebuild agy` na raiz ou `docker compose build --no-cache --pull`
nesta pasta. Builds comuns com cache podem reutilizar ferramentas antigas.
Locks e limites de compatibilidade mantidos pelo upstream são preservados.
Versões flutuantes favorecem atualização, não reprodutibilidade: mudanças ou
falhas do upstream podem quebrar builds ou compatibilidade. Não reintroduza pins
sem aprovação explícita do dono. Rebuilds não reiniciam contêineres nem atualizam
extensões montadas ou binários da home que tenham precedência no PATH.
