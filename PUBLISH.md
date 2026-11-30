# 发布到 CardputerZero 应用商店

包名 **`zerotuner`**（先到先得，首次发布者拥有）、share_code **`ZTNR`**、
应用名 **ZeroTuner**。

## 现在到哪一步了

| 项目 | 状态 |
|---|---|
| `.deb` 包 | ✅ `dist/zerotuner_0.1.0_arm64.deb`（522 KB，26 个文件，结构已自检） |
| `app-builder.json` | ✅ 已填（分类 Media + Education，权限只有 microphone=true） |
| 商店截图 | ✅ 3 张，正好 320×170（`assets/images/screenshot0*.png`） |
| 图标 | ✅ 256×256 正方形 |
| LICENSE | ✅ MIT |
| GitHub 仓库 | ⬜ **需要建**（`source_repo` 必须真实可访问） |
| 真机演示视频 | ⬜ **需要设备**（首次上架强制要求） |
| GitHub 登录 | ⬜ **需要你本人** |

## 为什么必须你本人操作

商店的发布链路是 GitHub PR，三条硬约束都绑在账号上：

1. **包名归属**：`zerotuner` 这个名字按 GitHub 登录名先到先得，谁先发布就归谁。
   之后只有那个人（或仓库管理员）能发新版本或撤包。
2. **认证方式**：`czdev login` 走 GitHub OAuth device flow，要在浏览器里点授权。
   我这边没有你的 token，也拿不到。
3. **首次上架必须传视频**：PR 评论区要贴一段真机演示（启动 → 拨弦 → 界面响应 → 退出），
   没有不批。机器还没到，这一步暂时做不了。

## 机器到手后的操作（约 10 分钟）

```bash
# 1. 建仓库并推代码（网页建空仓库即可）
git init && git add -A && git commit -m "ZeroTuner 0.1.0"
git remote add origin git@github.com:Abbbel314/zerotuner.git
git push -u origin main

# 2. 拿上架工具（纯 Python，不用 Rust）
git clone https://github.com/CardputerZero/AppBuilder.git
cd AppBuilder && ./czdev login        # 浏览器里点授权

# 3. 回到项目目录发布（deb 已经在 dist/ 里）
cd /path/to/cpz-tuner
/path/to/AppBuilder/czdev bump    --deb dist/zerotuner_0.1.0_arm64.deb
/path/to/AppBuilder/czdev publish --deb dist/zerotuner_0.1.0_arm64.deb
```

`czdev` 需要 `dpkg-deb`，所以第 3 步在 WSL/Debian 里跑。实在没有 Linux 环境，
就把仓库丢给 AppBuilder 的 GitHub Actions 在线交叉编译，或者用网页上传：
<https://dev.cardputer.cc/>

## 视频怎么录

设备上先验一遍再录，别录失败的重来：

```bash
sudo apt install --no-install-recommends ./zerotuner_0.1.0_arm64.deb
zerotuner --measure 5      # 先确认麦克风通路，能出 "→ 6弦 E2 +3" 再录
zerotuner                  # 进界面
```

30 秒足够：启动 → 拨 6 弦（指针动、显示 E2）→ 按 `4` 换尤克里里 → 按 `6` 听参考音 → Esc 退出。

## 发版前最后检查

- [ ] `assets/images/` 里的截图和当前界面一致（改过 UI 就重新跑 `python preview.py` 并替换）
- [ ] `app-builder.json` 的 `version` 和 deb 文件名里的版本一致
- [ ] `source_repo` 指向真实公开仓库
- [ ] 权限声明只留 `microphone: true`（现在就是）
- [ ] 本地先 `python -m unittest discover -s tests` 跑一遍，34 个测试要全绿
