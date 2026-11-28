# workbuddy-checkin

WorkBuddy 每日自动签到，多账号、国内版 + 国际版都支持。

> 非官方项目，和 WorkBuddy / CodeBuddy 官方无关。用之前先看下面的规则说明，风险自担。

## 能做什么

- **多账号**：国内版、国际版账号可以混着加，每个账号独立签到、独立记录。
- **国内版（cn）**：每天 08:00–10:00 之间，每个账号随机错开一个时间，调官方每日签到接口，成功 +100 积分，已签过不算失败。
- **国际版（saas）**：没有国内那种签到接口，走的是官方 Daily Active Bonus——每天通过 WorkBuddy / CodeBuddy 客户端发起一次有效 AI 对话算活跃，Free +30 / 天、Pro +50 / 天，积分一般第二天到账。网页端发起的对话不算，只打开登录也不算。
- **国际版第二天核对**：发对话当天只记“待确认”，第二天拿余额和发送前的基线比，真的多了 +30（Pro +50）才算成功，否则算失败，绝不当天冒充成功。
- **只报真实数据**：拉不到的积分、到期时间显示 `—`，不编数字。
- **GitHub Actions 定时跑**：不用自己挂服务器，每天自动跑一次，也支持手动点一下立即跑。

## 国际版怎么才算活跃

官方订阅政策里写的是：当天通过 WorkBuddy 或 CodeBuddy 客户端发起至少一次有效 AI 对话或任务。太短的问候（比如一个 `hi`）可能被判定为非有效会话，所以脚本默认发一段有实质内容的问题，先建一个新会话，再以客户端风格发出去，流式读完才算发完。

另外官方政策把脚本 / 插件 / 模拟器产生的活跃列为一般不计入、奖励可能被取消的情况，自动发对话本身就有这个风险，自己权衡再用。

## 快速开始

### 1. 准备 token

只支持 OAuth 登录的账号。`ck_` 开头的 key 调签到接口会被官方拒绝。

- 国内版：在 CodeBuddy 里登录后取 OAuth token。
- 国际版：**必须用桌面客户端登录后取的 token**，网页控制台（`azp=console`）的 token 查积分没问题，但发对话会被上游拒（HTTP 400 code 11128 `request illegal`）。

token 是你自己的凭证，**绝不要写进代码、不要提交到仓库、不要发给别人**。

### 2. 本地跑

```bash
pip install -r requirements.txt
cp config.example.json config.json
# 把 config.json 里 "PASTE_YOUR_TOKEN_HERE" 换成你自己的 token
python src/workbuddy_checkin.py
```

也可以用环境变量，不写文件：

```bash
export WORKBUDDY_ACCOUNTS_JSON='[{"name":"号1","realm":"cn","token":"...","enabled":true}]'
python src/workbuddy_checkin.py
```

### 3. GitHub Actions 每天自动跑

1. 把这个仓库 Fork / 复制到你自己的 GitHub 账号下。
2. 在仓库 Settings → Secrets and variables → Actions 里加一个 Secret，名字 `WORKBUDDY_ACCOUNTS_JSON`，值就是上面那种 JSON（多个账号放一个数组里）。
3. `.github/workflows/checkin.yml` 每天 08:00（北京时间）自动跑一次，每个账号在 08:00–10:00 内随机错开时间签到。想立即试一次就去 Actions 里点 Run workflow。
4. 跑完的结果看 Actions 日志，`state.json` 只存在 Actions 的运行记录里，不会写回仓库。

`config.json` 已被 `.gitignore` 忽略，正常情况下不会被提交，提交前自己再检查一遍 `git status`。

## 配置说明

`config.example.json`：

```json
{
  "window_start_hour": 8,
  "window_end_hour": 10,
  "accounts": [
    {
      "name": "号1",
      "realm": "cn",
      "token": "PASTE_YOUR_TOKEN_HERE",
      "enabled": true
    },
    {
      "name": "国际1",
      "realm": "saas",
      "token": "PASTE_YOUR_TOKEN_HERE",
      "enabled": true
    }
  ]
}
```

- `realm`：`cn` 是国内版，`saas` 是国际版，别填错，填错了签到接口就走错了。
- `enabled: false` 的账号会被跳过，不签也不报错。
- 国内版签到接口：`POST https://www.codebuddy.cn/v2/billing/meter/daily-checkin`
- 国际版活跃对话：`POST https://www.workbuddy.ai/v2/chat/completions`，先 `POST https://www.workbuddy.ai/console/as/conversations/v2` 建新会话，system 消息放最前面，`max_tokens` 4096。

## 文件说明

- `src/workbuddy_checkin.py`：主脚本，国内签到 + 国际活跃 + 第二天核对都在里面。
- `.github/workflows/checkin.yml`：每天定时跑的 Actions 配置。
- `config.example.json`：配置模板，照着抄，别直接改这个文件提交 token。
- `state.json`：本地跑的时候自动生成，记每个国际账号发对话前的积分基线和待确认状态，仅供第二天核对用，不要提交。

## 常见问题

- **国内号提示已签过**：当天已经签过了，不算失败，脚本会直接记已签。
- **国际号当天显示“待确认”**：这是故意的，当天发完对话看不出积分，必须第二天核对到账了才算成功。
- **国际号发对话报 400 code 11128**：基本是 token 渠道不对，换桌面客户端登录后取的 token 再试。
- **超时 / 连接被重置**：上游不稳，先等一会儿手动再跑一次，别连续狂点。

## License

MIT，见 `LICENSE`。
