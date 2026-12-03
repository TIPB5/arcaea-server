# Arcaea Server（私服）

Arcaea 7.3.1c 私服：复刻官方客户端 API（51 个端点），支持用户名/密码注册登录、
成绩提交与校验（submission_hash 反作弊）、云存档、PTT 计算（7.0+ 新公式）、
排行榜/好友、曲库实时更新、歌曲上传下载、Web 管理后台。
客户端工程：[arcaea-shell](https://github.com/TIPB5/arcaea-shell)。

## 功能

- **账户**：用户名+密码注册登录（Basic 认证 → Bearer token），预留邮箱验证位
- **成绩**：`score/token` → `score/song` 两段式；submission_hash 与分数自洽双重校验
- **PTT**：单曲 rating 三段式 + 通关 +0.2；总 PTT = (Σbest50+Σbest10)/60（7.0+ 新公式）
- **云存档**：`user/me/save` 8 组 data+checksum（md5 校验）
- **曲库实时更新**：`data/baseline/*.json`（songlist/packlist/unlocks/maps）+ 管理后台条目
  合并下发；客户端重启即生效
- **歌曲分发**：`serve/download/me/song` 清单 + 一次性 token URL 下载（防重放）
- **Web 管理后台**：`/admin/` —— 用户管理、排行榜、曲库条目、歌曲/基线上传

## 宝塔 + Docker 部署（生产验证通过）

```bash
# 服务器上（宝塔终端 / SSH）
cd /www/data
git clone https://github.com/TIPB5/arcaea-server.git
cd arcaea-server
mkdir -p data/baseline

# 配置公网地址（用于下载 URL 拼接）
echo 'ARCAEA_BASE_URL=https://你的域名' > .env

# 构建并启动（宝塔 Docker 管理器可见容器 arcaea-server）
docker compose up -d --build

# 健康检查
curl -s localhost:8090/health     # {"ok":true,"version":"7.3.1c"}
```

端口默认 `127.0.0.1:8090`（避开常见占用；可改 docker-compose.yml）。
云服务器无公网端口时用 Cloudflare Tunnel 指向 `http://localhost:8090` 即可。

> ⚠️ Cloudflare 会拦截无浏览器 UA 的请求（Bot 防护）。
> 真实客户端 UA 正常；如遇 403，在 CF 安全设置里对该主机名关闭 Browser Integrity Check。

## 管理后台

- 地址：`https://你的域名/admin/`
- 初始管理员：环境变量 `ARCAEA_ADMIN` / `ARCAEA_ADMIN_PW`（默认 admin / arcaea-admin，**上线请修改**）
- 能力：用户增删查、PTT 排行榜、曲库条目（song/pack/unlock JSON）、歌曲资源上传、
  基线文件上传（songlist.json 等，含谱面定数）

## 曲库基线（data/baseline/）

| 文件 | 内容 | 来源 |
|---|---|---|
| songlist.json | 570 首曲目元数据 + 谱面定数（PTT 计算依据） | 原包 `assets/songs/songlist` |
| packlist.json | 64 个曲包 | `assets/songs/packlist` |
| unlocks.json | 解锁条件 | `assets/songs/unlocks` |

通过管理后台「基线上传」或直接放入 `data/baseline/`（容器卷 `./data:/data`）。
无基线时服务器可运行但曲目 PTT 计为 unrank。

## API 概览

响应信封 `{success:true,value:T}` / `{success:false,error_code,extra}`；
URL 兼容任意混淆前缀（`/{prefix}/auth/login` 与 `/auth/login` 等价）。
字段级协议见 [arcaea-shell/docs/arcaea_api_protocol.md](https://github.com/TIPB5/arcaea-shell/blob/main/docs/arcaea_api_protocol.md)。

```
POST /auth/login              Basic(name:pass) + grant_type → {access_token,...}
POST /user                    注册（username/password/name/email）
GET  /user/me                 用户全量数据
GET/POST /user/me/save        云存档（8 组 data+checksum）
GET  /score/token             游玩 token
POST /score/song              成绩提交（submission_hash 校验）
GET  /serve/download/me/song  歌曲下载清单（checksum + 一次性 token URL）
GET  /songs/songlist          实时曲库（基线+后台条目合并）
GET  /admin/                  Web 管理后台
```

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| ARCAEA_BASE_URL | http://localhost:8080 | 下载 URL 前缀（填公网地址） |
| ARCAEA_ADMIN | admin | 初始管理员用户名 |
| ARCAEA_ADMIN_PW | arcaea-admin | 初始管理员密码 |
| ARCAEA_DATA | /data | 数据目录（卷） |
| ARCAEA_SONGS | /data/songs | 歌曲存储 |

## 测试

```bash
.venv/Scripts/python _smoke_test.py        # 74 项协议冒烟（本地）
python scripts/smoke_public.py https://你的域名   # 公网全链路冒烟
python scripts/download_test.py            # 上传→清单→token 下载→MD5 核对
```
