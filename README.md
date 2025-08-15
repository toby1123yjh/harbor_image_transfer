# Harbor镜像迁移工具

一个高效的Harbor镜像迁移工具，支持增量同步、并发传输和Kubernetes部署自动更新。

## 特性

- 🚀 **增量同步**: 自动跳过已存在的镜像层，提高迁移效率
- ⚡ **并发传输**: 支持多线程并行迁移，可配置线程数
- 📊 **进度监控**: 实时显示迁移进度和传输速率
- 🎯 **K8s集成**: 自动更新Kubernetes部署配置
- 📈 **历史记录**: 完整的迁移历史和详细报告
- 🛠️ **CLI友好**: 丰富的命令行界面和参数选项

## 安装

```bash
# 安装依赖
pip install -r requirements.txt

# 给脚本执行权限 (Linux/macOS)
chmod +x run.sh
```

## 配置

创建 `config.yaml` 配置文件：

```yaml
# 源Harbor配置
source_harbor:
  url: "https://source-harbor.example.com"
  username: "admin"
  password: "password"
  insecure: false

# 目标Harbor配置  
target_harbor:
  url: "https://target-harbor.example.com"
  username: "admin"
  password: "password"
  insecure: false

# 镜像列表
images:
  - source: "source-harbor.com/project/app:v1.0"
    target: "target-harbor.com/project/app:v1.0"
    deployment_name: "my-app"
    namespace: "default"

# 可选配置
options:
  log_level: "INFO"        # DEBUG/INFO/WARNING/ERROR
  progress: true           # 是否显示进度条
```

## 使用方法

### 基本迁移
```bash
# 使用默认配置迁移
python harbor_migration.py migrate

# 使用自定义配置
python harbor_migration.py migrate -c my-config.yaml

# 调整并发数和日志级别
python harbor_migration.py migrate -w 10 --log-level DEBUG
```

### Kubernetes集成
```bash
# 迁移完成后自动更新K8s部署
python harbor_migration.py migrate

# 仅更新K8s部署(不迁移镜像)
python harbor_migration.py update-deployment

# 仅生成K8s更新脚本
python harbor_migration.py generate-script
```

### 报告和历史
```bash
# 查看迁移历史
python harbor_migration.py report --list


### 使用包装脚本 (Linux/macOS)
```bash
# 基本迁移
./run.sh migrate

### 项目文件结构
```
harbor_image_transfer/
├── src/                          # 核心源代码目录
│   ├── __init__.py              # Python包标识
│   ├── config.py                # 配置管理和验证
│   ├── harbor_client.py         # Harbor API客户端
│   ├── migrator.py              # 核心迁移逻辑
│   ├── migration_history.py     # 历史记录管理
│   └── report_generator.py      # 报告生成系统
├── harbor_migration.py          # 主程序入口点和CLI
├── run.sh                       # Bash包装脚本
├── config.yaml                  # 配置文件示例
├── requirements.txt             # Python依赖
├── scripts/                     # 生成的脚本目录
     └── update_deployments.sh   # K8s部署更新脚本

```
