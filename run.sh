#!/bin/bash

# Harbor镜像迁移工具包装脚本
# 简化常见操作的使用

set -e

# 脚本目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN_SCRIPT="$SCRIPT_DIR/harbor_migration.py"

# 默认配置文件
DEFAULT_CONFIG="$SCRIPT_DIR/config.yaml"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 打印彩色信息
print_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# 显示帮助信息
show_help() {
    cat << EOF
Harbor镜像迁移工具包装脚本

用法:
  $0 [选项] [命令]

命令:
  migrate                执行镜像迁移（默认命令）
  update-deployment      更新Kubernetes部署
  generate-script        生成Kubernetes更新脚本
  help                   显示此帮助信息

选项:
  -c, --config FILE      指定配置文件 (默认: config.yaml)
  -w, --workers NUM      并发工作线程数 (默认: 5)
  -l, --log-level LEVEL  日志级别 (DEBUG/INFO/WARNING/ERROR)
  --no-k8s              不自动生成Kubernetes更新脚本
  --dry-run             仅显示将要执行的命令，不实际执行
  -h, --help            显示此帮助信息

示例:
  $0                              # 使用默认配置执行迁移
  $0 migrate -c custom.yaml       # 使用自定义配置文件
  $0 migrate -w 10 -l DEBUG       # 使用10个线程，DEBUG日志
  $0 update-deployment            # 更新Kubernetes部署
  $0 generate-script              # 仅生成脚本
  $0 --dry-run migrate            # 显示将要执行的命令

配置文件示例位置: $SCRIPT_DIR/config.yaml
EOF
}

# 检查Python和依赖
check_requirements() {
    if ! command -v python3 &> /dev/null; then
        print_error "Python3 未找到，请先安装Python3"
        exit 1
    fi
    
    if [ ! -f "$MAIN_SCRIPT" ]; then
        print_error "主脚本未找到: $MAIN_SCRIPT"
        exit 1
    fi
    
    # 检查requirements.txt中的依赖
    if [ -f "$SCRIPT_DIR/requirements.txt" ]; then
        if ! python3 -c "
import sys
try:
    import requests, yaml, tqdm
    print('Dependencies OK')
except ImportError as e:
    print(f'Missing dependency: {e}')
    sys.exit(1)
" &> /dev/null; then
            print_warning "某些Python依赖可能缺失，请运行: pip install -r requirements.txt"
        fi
    fi
}

# 检查配置文件
check_config() {
    local config_file="$1"
    if [ ! -f "$config_file" ]; then
        print_error "配置文件未找到: $config_file"
        print_info "请创建配置文件或使用 -c 指定正确的配置文件路径"
        exit 1
    fi
}

# 解析命令行参数
parse_args() {
    COMMAND="migrate"
    CONFIG_FILE="$DEFAULT_CONFIG"
    WORKERS=""
    LOG_LEVEL=""
    NO_K8S_FLAG=""
    DRY_RUN=false
    EXTRA_ARGS=()
    
    while [[ $# -gt 0 ]]; do
        case $1 in
            -h|--help)
                show_help
                exit 0
                ;;
            -c|--config)
                CONFIG_FILE="$2"
                shift 2
                ;;
            -w|--workers)
                WORKERS="$2"
                shift 2
                ;;
            -l|--log-level)
                LOG_LEVEL="$2"
                shift 2
                ;;
            --no-k8s)
                NO_K8S_FLAG="--no-k8s-script"
                shift
                ;;
            --dry-run)
                DRY_RUN=true
                shift
                ;;
            migrate|update-deployment|generate-script)
                COMMAND="$1"
                shift
                ;;
            help)
                show_help
                exit 0
                ;;
            *)
                EXTRA_ARGS+=("$1")
                shift
                ;;
        esac
    done
}

# 构建Python命令
build_command() {
    local cmd_args=("python3" "$MAIN_SCRIPT")
    
    # 添加全局参数
    if [ -n "$CONFIG_FILE" ]; then
        cmd_args+=("-c" "$CONFIG_FILE")
    fi
    
    if [ -n "$LOG_LEVEL" ]; then
        cmd_args+=("--log-level" "$LOG_LEVEL")
    fi
    
    # 添加子命令
    cmd_args+=("$COMMAND")
    
    # 添加子命令特定参数
    case "$COMMAND" in
        migrate)
            if [ -n "$WORKERS" ]; then
                cmd_args+=("-w" "$WORKERS")
            fi
            if [ -n "$NO_K8S_FLAG" ]; then
                cmd_args+=("$NO_K8S_FLAG")
            fi
            ;;
    esac
    
    # 添加额外参数
    cmd_args+=("${EXTRA_ARGS[@]}")
    
    echo "${cmd_args[@]}"
}

# 执行命令
execute_command() {
    local cmd="$1"
    
    if [ "$DRY_RUN" = true ]; then
        print_info "DRY RUN模式 - 将要执行的命令:"
        echo "$cmd"
        exit 0
    fi
    
    print_info "开始执行: $COMMAND"
    print_info "配置文件: $CONFIG_FILE"
    
    if [ -n "$LOG_LEVEL" ]; then
        print_info "日志级别: $LOG_LEVEL"
    fi
    
    if [ -n "$WORKERS" ] && [ "$COMMAND" = "migrate" ]; then
        print_info "并发线程数: $WORKERS"
    fi
    
    echo
    
    # 执行命令
    eval "$cmd"
    local exit_code=$?
    
    echo
    if [ $exit_code -eq 0 ]; then
        print_success "命令执行成功"
    else
        print_error "命令执行失败，退出码: $exit_code"
        exit $exit_code
    fi
}

# 主函数
main() {
    print_info "Harbor镜像迁移工具 - 包装脚本"
    echo
    
    # 解析参数
    parse_args "$@"
    
    # 检查环境
    check_requirements
    
    # 检查配置文件
    check_config "$CONFIG_FILE"
    
    # 构建并执行命令
    local cmd
    cmd=$(build_command)
    execute_command "$cmd"
}

# 如果直接运行此脚本，则调用main函数
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi
