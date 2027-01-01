<div align="center">
  <img src="assets/logo_zh.png" width=256></img>
<p><strong>低成本、可规模化的‘一对一’教师智能体。</strong></p>

[English](README.md) | 简体中文

</div>

AI师傅面向老师、讲师、培训与教育团队，提供“可扩展的一对一教学代理”。你将一次性输入专业知识与教学意图，AI师傅负责按学习者画像实时个性化讲解、互动追问、测评与反馈闭环，把你的人效与体验同时放大。

开发者为 AI 师傅团队和哈尔滨工业大学智能软件工程研究中心。

# 核心能力

- 个性化讲解引擎：基于学习者画像（背景/目标/水平）动态生成讲解路径与用词风格。
- 互动式答疑与追问：在学习会话中自动拆解问题、反问澄清、给出下一步行动。
- 快速搭建课程：老师通过 MarkdownFlow 创作，即可生成完整的课程内容。
- 降低交付成本：大幅减少重复讲解与答疑，每个学习者都能获得“专属 AI 家教”体验。
- 多端集成：支持在网站、课程平台、企业内训门户等场景嵌入。

# 使用场景

- 知识付费讲师：把一份教案交给 AI-Shifu，学员可得到个性化讲解和实时互动。
- 企业培训：一次性录入培训内容，员工根据岗位和背景获取差异化学习路径。
- 教育工作者：将教学大纲交给 AI-Shifu，生成个性化辅导内容、答疑助手。

# 开发计划

- [ ] 写作智能体，快速生成、维护剧本
- [ ] 知识库
- [ ] 语音输入输出

# 使用 AI 师傅

## 平台

[AI-Shifu.com](https://ai-shifu.com) 是一个由 AI 师傅开源项目驱动的教育平台。可以在上面学习各种 AI 课程。

## 自建站

> 如需从源代码安装，请参考 [安装手册](INSTALL_MANUAL.md)。

请先确认你的机器已经安装好[Docker](https://docs.docker.com/get-docker/)和[Docker Compose](https://docs.docker.com/compose/install/)。
配置安装程序还需要在 Linux、macOS 或 WSL 中运行 Python 3.10 及以上版本。

### 快速启动（Docker）

```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu/docker

# 直接使用 Docker 模板配置
python3 ../scripts/prepare_env.py

# 编辑 .env：填写模型服务商 API Key，并将 LLM_MODEL_1_ID
# 设置为该服务商已配置的文本模型 ID（必填，没有默认值）。
# LLM_MODEL_1_NAME 可选；未填写或留空时直接显示模型 ID。

# 启动全部服务
docker compose -f docker-compose.latest.yml up -d
```

说明

- 启动 API 和 Celery 前必须配置 `LLM_MODEL_1_ID`，且没有默认值；数据库迁移等引导命令可以在尚未配置时运行。2–9 号模型 ID 可选，支持跳号。所有编号的 `NAME` 均可选，未填写或留空时直接显示该编号配置的模型 ID；只有名称、没有模型 ID 的编号不会展示。历史课程中的无效选择自动使用 1 号，无需数据清洗。
- 已有安装升级前，请按照[编号模型升级说明](INSTALL_MANUAL.md#upgrading-to-numbered-models)完成新编号配置，再启动新镜像；latest、固定版本和开发模式均适用。
- 启动时若系统中还没有管理员，会自动创建 `admin` 账号并生成随机密码，该账号是管理员和老师，并可查看内置 Demo 课程。用 `docker logs ai-shifu-api` 查看密码，登录后请在账号菜单中修改。普通登录（即使是第一个账号）不会获得管理员角色。
- `UNIVERSAL_VERIFICATION_CODE` 仅用于本地开发，只有 `ENV` 设为 `development` 等开发或测试取值时才生效；其他取值（包括默认的 `production`）一律忽略。之前依赖它登录的已有部署，请参阅[升级：通用验证码](INSTALL_MANUAL.md#upgrading-universal-verification-code)。
- `docker-compose.latest.yml` 使用 `:latest` 镜像标签，适合希望获取最新构建的场景（或在本地构建 `:latest` 镜像后启动）；全新安装固定版本时，需同时使用下方的 `docker-compose.yml` 与 `docker-compose.secret-key.yml`。
- 安装程序首次创建 `.env` 时会生成独立随机的 `SECRET_KEY`，文件权限为仅当前用户可读写。重启、升级以及所有后端容器和 worker 都复用该文件；请安全备份。已有文件只校验、不覆盖，修改前请阅读[密钥保留与恢复说明](INSTALL_MANUAL.md#secret-key-preservation-and-recovery)。

### 使用 Docker Hub 镜像（需定制时）

```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu/docker

# 创建私有配置，并自动生成 SECRET_KEY
python3 ../scripts/prepare_env.py

# 编辑 .env，必须同时配置服务商密钥和 1 号模型 ID：
# - 服务商密钥，变量名与 LiteLLM 一致：OPENAI_API_KEY / DASHSCOPE_API_KEY / ...
# - LLM_MODEL_1_NAME：可选的显示名称；留空时显示该编号配置的模型 ID
# - LLM_MODEL_1_ID：LiteLLM 模型 ID，例如 openai/gpt-4o，没有默认值
# - SQLALCHEMY_DATABASE_URI：默认指向 docker 中的 MySQL 服务
# - REDIS_HOST：可选；如需 Redis 缓存/锁可配置外部 Redis（留空则禁用）
# - SECRET_KEY：已由安装程序生成并保存，请保留该值
# - UNIVERSAL_VERIFICATION_CODE：仅限开发使用的测试验证码，ENV=production 时不生效

docker compose -f docker-compose.latest.yml up -d

# 全新安装固定版本时，可改用以下命令（需要 Compose 2.24.4+）：
docker compose -f docker-compose.yml -f docker-compose.secret-key.yml up -d
```


### 开发模式（dev_in_docker.sh）


```bash
git clone https://github.com/ai-shifu/ai-shifu.git
cd ai-shifu/docker

python3 ../scripts/prepare_env.py
# 在 .env 中填入模型 API Key，并将 LLM_MODEL_1_ID
# 设置为该服务商已配置的文本模型 ID。
# LLM_MODEL_1_NAME 可选；留空时显示该编号配置的模型 ID。

./dev_in_docker.sh
```

`dev_in_docker.sh` 会从本地源码构建后端与前端镜像，并启动 `docker-compose.dev.yml`（包含热更新和挂载代码目录），适合日常开发迭代。

如果 `.env` 缺失，开发脚本会在构建前停止。全新安装请先执行上方配置安装命令；已有实例应从备份恢复原配置，避免丢失密钥后误生成新值。

脚本会在构建 Web 镜像前记录当前检出的提交，让用户菜单显示对应的源码版本。
不含 Git 元数据的源码压缩包只显示软件包版本号。

如果直接用 Compose 启动开发环境，请在 `docker/` 目录运行：

```bash
git rev-parse HEAD > ../src/web/.app-build-sha 2>/dev/null || rm -f ../src/web/.app-build-sha
docker compose -f docker-compose.dev.yml up --build -d
```

切换到其他提交后，再次启动时需重新生成标记并构建，避免已有开发镜像保留旧的提交号。

### Compose 文件的区别

- `docker-compose.latest.yml`：跟随 `:latest` 镜像标签，获取最新构建（或你本地打的 `latest` 镜像），适合快速验证。
- `docker-compose.yml`：固定到具体版本号。全新安装时，每次 Compose 命令都需加上 `-f docker-compose.secret-key.yml` 以使用自动生成的密钥。已有部署继续保留原命令和实际生效的密钥，迁移方式见安装手册。

### 访问

Docker 启动后：

1. 用浏览器打开 `http://localhost:8080`，访问 Web 前端（学习端与课程管理端）
2. 全新安装时，选择密码登录，用户名 `admin`，密码见 `docker logs ai-shifu-api` 中最后一次输出（开发模式为 `docker compose -f docker-compose.dev.yml logs ai-shifu-api-dev`）。首次登录之前，每次启动都会输出新密码。已有管理员的安装不会创建 `admin` 账号，也不会输出新密码，请继续使用原有账号登录
3. 登录后在账号菜单中修改生成的密码；`admin` 已是管理员与老师

## 国际化（i18n）

- 共享翻译位于 `src/i18n/<locale>/**/*.json`，后端与 Web 前端共用。
- [统一 i18n 指南](docs/references/i18n.md)包含产品语言交付清单、规范、脚本与 CI 校验。
- 前端支持的语言以 `src/i18n/locales.json` 为准。
