# TimeAIGC 动态预演已更名

**[打开新版安装目录 · timeaigc-previs](https://github.com/jeasenlee2005/TimeAIGC_skills/tree/main/skills/timeaigc-previs)**　·　[下载 v2.3 安装包](https://github.com/jeasenlee2005/TimeAIGC_skills/blob/main/packages/timeaigc-previs-v2.3.zip?raw=1)

预演从 `timeaigc-blender-scene-previs` 改名为 `timeaigc-previs`。版本仍为 v2.3，继续支持 Blender、Three.js 和 C++，保留导演台和片段目录。

这个地址保留给旧书签。这里仅提供迁移说明，安装工具需要上方含 `SKILL.md` 的新目录。以后请使用 `$timeaigc-previs` 调用。

## 交给 Agent 安装或升级

复制下面这段话给你的 Agent。

```text
请从 https://github.com/jeasenlee2005/TimeAIGC_skills/tree/main/skills/timeaigc-previs 安装或升级 TimeAIGC 动态预演。
先检查是否已安装 timeaigc-blender-scene-previs 或 timeaigc-previs。
如果没有旧版，按新名称安装一次即可。若新版已是当前版本，直接复用。
如果存在旧版，先保存草稿，核对本地改动并备份，再将验证过的新版放到同一安装范围下的 timeaigc-previs 目录。
确认新入口可用后，把旧目录保存在 Skill 扫描范围之外，仅保留一个有效入口。
请保留原项目目录、已保存的预演、批注和环境缓存。安装后核对 SKILL.md 的名称和调用名。
```

## 之前的工程怎么打开

在新对话里说「用 `$timeaigc-previs` 打开我的项目，继续修改第 3 段」。也可以按剧情或对白查找。若以前的指令写死了旧路径，请把其中的 Skill 目录名改成 `timeaigc-previs`。工程目录、版本号和片段编号都可以沿用。
