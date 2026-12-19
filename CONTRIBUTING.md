# 参与 AI Archive

欢迎推荐模型、补充魔搭来源、报告问题或改进代码。由维护者审核和发布。没有编程经验也可以参与。

## 选一个入口

| 想做什么 | 从哪里开始 |
| --- | --- |
| 推荐新模型、跟踪权重或更新版本 | [模型推荐](https://github.com/yuanxing-ai/AI-Archive/issues/new?template=model.yml) |
| 提交魔搭或其他公开来源 | [补充下载源](https://github.com/yuanxing-ai/AI-Archive/issues/new?template=source.yml) |
| 下载中断、校验异常或界面问题 | [报告故障](https://github.com/yuanxing-ai/AI-Archive/issues/new?template=bug.yml) |
| 提交功能建议 | [先搜索现有讨论](https://github.com/yuanxing-ai/AI-Archive/issues) |
| 报告可能泄露数据、错误删除文件等安全问题 | [安全报告指南](SECURITY.md) |

只提交公开链接、相对文件名和脱敏信息。请勿上传模型权重、私人库存、原始日志、账号令牌或下载签名链接。相同名称和文件大小不足以判断镜像是否一致。缺少可比 SHA-256 时请明确标注“待核”。新模型经审核后由维护者更新公共清单，无需自行修改发布分支。

## 提交代码

1. Fork 仓库，在自己的副本里从最新的 `main` 新建分支，例如 `fix/resume-progress`。涉及大改动时先开 Issue 沟通。
2. 一次 PR 聚焦一项改动。保留原有编号、版本身份、收藏记录和断点。新增行为请补测试，界面变更请同步中文说明。
3. 在带 Tk 的 Python 3.12 环境中，从项目根目录运行下列命令。使用临时目录和模拟文件，测试无需真实模型、Codex 或 GitHub 凭据。

   ```powershell
   python -B -m unittest discover -s tests -p "*.py"
   ```

4. 提交到个人分支，向 `yuanxing-ai/AI-Archive` 的 `main` 发起 Pull Request。说明改动前后的差异、验证方式和已知限制。截图请遮挡姓名和磁盘路径。
5. 维护者复核测试、下载来源和兼容性后决定是否合并。自动测试通过不代表已合并或已发布。发布由维护者单独执行。

## 授权约定

请确认你有权以 [GPL-3.0-only](LICENSE) 提交原创改动。引入第三方材料前请说明作者、原始链接、版本及许可，保留相应声明。贡献者保留自己的著作权，无需转让。

我们欢迎将改进提交给项目。个人自行修改使用不要求公开或提交 PR。向他人分发受 GPL 覆盖的修改版时，请按许可标明修改和日期，并在分发二进制时按第 6 条提供对应源码。分享链接或下载模型不改变模型的许可。

参与时请遵循[社区行为准则](CODE_OF_CONDUCT.md)。
