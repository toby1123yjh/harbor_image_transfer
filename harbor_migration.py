#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import yaml
import requests
import logging
import base64
import argparse
import time
import json
import subprocess
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from urllib3.exceptions import InsecureRequestWarning
from tqdm import tqdm
from typing import List
from src.config import Config, ConfigError
from src.harbor_client import HarborClient
from src.migrator import migrate_image, migrate_image_with_target
from src.migration_history import MigrationHistoryManager
from src.report_generator import ReportGenerator

# 禁用不安全连接警告
requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

# 配置日志
logger = logging.getLogger(__name__)




# 清理重复函数，使用src/migrator.py中的实现

def update_kubernetes_deployments(config):
    """
    在镜像上传完成后，更新 Kubernetes 部署
    
    参数:
        config: 配置文件内容
    """
    logger.info("\n" + "="*80)
    logger.info("[任务开始] Kubernetes 部署更新")
    logger.info("="*80)
    
    success_count = 0
    failed_count = 0
    
    # 全局 k8s 配置（可选）
    k8s_global = config.get('k8s', {}) if isinstance(config.get('k8s', {}), dict) else {}

    # 遍历配置中的镜像
    for image_config in config.get('images', []):
        try:
            # 只处理字典格式的配置
            if not isinstance(image_config, dict):
                continue
                
            # 获取目标镜像和部署名称
            target_image = image_config.get('target')
            # 兼容字段：deployment_name/name/resource_name
            deployment_name = image_config.get('deployment_name') or image_config.get('name') or image_config.get('resource_name')
            
            # 检查是否有部署名称
            if not deployment_name or not target_image:
                continue
            
            # 命名空间、上下文、资源类型
            namespace = image_config.get('namespace') or k8s_global.get('namespace')
            context = image_config.get('context') or k8s_global.get('context')
            kind = str(image_config.get('kind', 'deployment')).lower()
            if kind not in ('deployment', 'statefulset', 'daemonset'):
                kind = 'deployment'

            # 获取容器名称，如果未指定则使用部署名称
            container_name = image_config.get('container_name', deployment_name)
            
            logger.info(f"\n更新部署: {deployment_name}")
            logger.info(f"  镜像: {target_image}")
            logger.info(f"  容器: {container_name}")
            
            # 构建 kubectl 命令
            cmd = ["kubectl"]
            if context:
                cmd += ["--context", context]
            if namespace:
                cmd += ["-n", namespace]
            cmd += [
                "set", "image",
                f"{kind}/{deployment_name}",
                f"{container_name}={target_image}"
            ]
            
            logger.info(f"执行命令: {' '.join(cmd)}")
            
            # 执行命令
            result = subprocess.run(
                cmd, 
                stdout=subprocess.PIPE, 
                stderr=subprocess.PIPE,
                text=True
            )
            
            # 检查命令执行结果
            if result.returncode == 0:
                logger.info(f"[OK] 成功更新部署 {deployment_name}")
                success_count += 1
            else:
                logger.error(f"[FAIL] 更新部署 {deployment_name} 失败")
                logger.error(f"错误信息: {result.stderr}")
                failed_count += 1
                
        except Exception as e:
            logger.error(f"处理部署更新时发生错误: {e}")
            failed_count += 1
    
    logger.info("\n" + "="*80)
    logger.info(f"[完成] Kubernetes 部署更新")
    logger.info(f"  成功: {success_count}, 失败: {failed_count}")
    logger.info("="*80 + "\n")

def generate_kubernetes_update_script(config):
    """
    生成 Kubernetes 部署更新的 shell 脚本
    
    参数:
        config: 配置文件内容
    """
    logger.info("\n" + "="*80)
    logger.info("[任务开始] 生成 Kubernetes 部署更新脚本")
    logger.info("="*80)
    
    # 创建脚本目录
    os.makedirs('scripts', exist_ok=True)
    
    # 脚本文件路径
    script_path = 'scripts/update_deployments.sh'
    
    # 脚本内容
    script_content = [
        "#!/bin/bash",
        "",
        "# Kubernetes 部署更新脚本",
        "# 由 Harbor 迁移工具自动生成",
        "# 生成时间: " + time.strftime("%Y-%m-%d %H:%M:%S"),
        "",
        "echo '开始更新 Kubernetes 部署...'",
        ""
    ]
    
    # 全局 k8s 配置（可选）
    k8s_global = config.get('k8s', {}) if isinstance(config.get('k8s', {}), dict) else {}

    # 遍历配置中的镜像
    update_commands = []
    for image_config in config.get('images', []):
        try:
            # 只处理字典格式的配置
            if not isinstance(image_config, dict):
                continue
                
            # 获取目标镜像和部署名称
            target_image = image_config.get('target')
            # 兼容字段：deployment_name/name/resource_name
            deployment_name = image_config.get('deployment_name') or image_config.get('name') or image_config.get('resource_name')
            
            # 检查是否有部署名称
            if not deployment_name or not target_image:
                continue
            
            # 命名空间、上下文、资源类型
            namespace = image_config.get('namespace') or k8s_global.get('namespace')
            context = image_config.get('context') or k8s_global.get('context')
            kind = str(image_config.get('kind', 'deployment')).lower()
            if kind not in ('deployment', 'statefulset', 'daemonset'):
                kind = 'deployment'

            # 获取容器名称，如果未指定则使用部署名称
            container_name = image_config.get('container_name', deployment_name)
            
            # 构建 kubectl 命令
            parts = ["kubectl"]
            if context:
                parts += ["--context", context]
            if namespace:
                parts += ["-n", namespace]
            parts += ["set", "image", f"{kind}/{deployment_name}", f"{container_name}={target_image}"]
            cmd = " ".join(parts)
            
            # 添加到命令列表
            update_commands.append({
                "deployment": deployment_name,
                "kind": kind,
                "container": container_name,
                "image": target_image,
                "command": cmd
            })
            
        except Exception as e:
            logger.error(f"处理部署更新命令时发生错误: {e}")
    
    # 如果没有可更新的部署，则提示
    if not update_commands:
        logger.warning("未找到可更新的部署，脚本将为空")
        script_content.append("echo '没有找到可更新的部署'")
        script_content.append("exit 0")
    else:
        # 添加命令到脚本
        for i, update in enumerate(update_commands, 1):
            script_content.append(f"echo '[{i}/{len(update_commands)}] 更新部署: {update['deployment']}'")
            script_content.append(f"echo '  容器: {update['container']}'")
            script_content.append(f"echo '  镜像: {update['image']}'")
            script_content.append(f"{update['command']}")
            script_content.append("if [ $? -eq 0 ]; then")
            script_content.append(f"  echo '  [OK] 成功更新部署 {update['deployment']}'")
            script_content.append("else")
            script_content.append(f"  echo '  [FAIL] 更新部署 {update['deployment']} 失败'")
            script_content.append("fi")
            script_content.append("")
    
    # 添加脚本结束信息
    script_content.append("echo '部署更新完成'")
    
    # 写入脚本文件 - 显式指定 UTF-8 编码
    try:
        with open(script_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(script_content))
        
        # 设置可执行权限
        os.chmod(script_path, 0o755)
        
        logger.info(f"[OK] 部署更新脚本已生成: {script_path}")
        logger.info(f"共包含 {len(update_commands)} 个部署更新命令")
        
    except Exception as e:
        logger.error(f"[FAIL] 生成脚本失败: {e}")
    
    logger.info("\n" + "="*80)
    logger.info("[完成] 生成 Kubernetes 部署更新脚本")
    logger.info("="*80 + "\n")

def setup_logging(level='INFO', log_file='harbor_migration.log'):
    """设置日志配置"""
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_file)
        ]
    )
    logger.setLevel(log_level)

def cmd_migrate(args):
    """执行镜像迁移命令"""
    try:
        cfg = Config.from_yaml(args.config)
    except ConfigError as e:
        logger.error(str(e))
        sys.exit(1)
    
    # 设置日志级别
    log_level = args.log_level or cfg.options.log_level
    setup_logging(log_level)
    
    # 创建历史管理器
    history_manager = MigrationHistoryManager()
    session_id = history_manager.generate_session_id()
    session = history_manager.create_session(
        session_id=session_id,
        config_file=args.config,
        worker_count=args.workers or 5,
        log_level=log_level
    )
    
    logger.info(f"开始迁移会话: {session_id}")
    
    # 创建Harbor客户端
    source_harbor = cfg.source_harbor
    target_harbor = cfg.target_harbor
    
    source_client = HarborClient(
        source_harbor['url'],
        source_harbor['username'],
        source_harbor['password'],
        source_harbor.get('insecure', False)
    )
    
    target_client = HarborClient(
        target_harbor['url'],
        target_harbor['username'],
        target_harbor['password'],
        target_harbor.get('insecure', False)
    )
    
    # 迁移镜像
    images = cfg.images
    success_count = 0
    failed_count = 0
    skipped_count = 0
    total_bytes = 0
    error_messages = []
    
    # 更新会话的总镜像数
    session.total_images = len(images)
    
    # 创建任务列表
    tasks = []
    
    # 使用线程池并行处理
    max_workers = args.workers or 5
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # 提交所有任务到线程池
        for image_config in images:
            if isinstance(image_config, dict):
                source_image = image_config['source']
                target_image = image_config['target']
                # 提交任务到线程池
                task = executor.submit(migrate_image_with_target, source_client, target_client, source_image, target_image, cfg.options.progress, history_manager, session_id)
                tasks.append(task)
            else:
                # 兼容旧格式
                task = executor.submit(migrate_image, source_client, target_client, image_config, cfg.options.progress, history_manager, session_id)
                tasks.append(task)
        
        # 处理任务结果
        for task in tasks:
            try:
                result = task.result()  # 等待任务完成并获取结果
                if result:
                    success_count += 1
                else:
                    failed_count += 1
            except Exception as e:
                logger.error(f"迁移镜像时发生错误: {e}")
                failed_count += 1
                error_messages.append(str(e))
    
    # 完成会话
    session.end_time = datetime.now()
    session.successful_images = success_count
    session.failed_images = failed_count
    session.skipped_images = skipped_count
    session.error_summary = error_messages[:10]  # 保存前10个错误
    
    # 计算总传输量和平均吞吐量
    session_images = history_manager.get_session_images(session_id)
    session.total_bytes_transferred = sum(img.bytes_transferred for img in session_images)
    
    duration = (session.end_time - session.start_time).total_seconds()
    if duration > 0:
        session.average_throughput = session.total_bytes_transferred / duration
    
    history_manager.update_session(session)
    
    logger.info(f"迁移完成。成功: {success_count}, 失败: {failed_count}")
    logger.info(f"会话ID: {session_id}")
    
    # 如果启用自动生成K8s脚本
    if not args.no_k8s_script:
        generate_kubernetes_update_script(cfg.data)
    
    # 如果有失败的镜像，提示生成报告
    if failed_count > 0:
        logger.info(f"发现 {failed_count} 个失败的镜像，可使用以下命令生成详细报告:")
        logger.info(f"  python {sys.argv[0]} report --session {session_id}")
    
    return session_id

def cmd_update_deployment(args):
    """执行Kubernetes部署更新命令"""
    try:
        cfg = Config.from_yaml(args.config)
    except ConfigError as e:
        logger.error(str(e))
        sys.exit(1)
    
    # 设置日志级别
    log_level = args.log_level or cfg.options.log_level
    setup_logging(log_level)
    
    # 执行K8s部署更新
    update_kubernetes_deployments(cfg.data)

def cmd_generate_script(args):
    """生成Kubernetes更新脚本命令"""
    try:
        cfg = Config.from_yaml(args.config)
    except ConfigError as e:
        logger.error(str(e))
        sys.exit(1)
    
    # 设置日志级别
    log_level = args.log_level or cfg.options.log_level
    setup_logging(log_level)
    
    # 生成K8s更新脚本
    generate_kubernetes_update_script(cfg.data)

def cmd_report(args):
    """生成迁移报告命令"""
    # 设置日志级别（使用配置文件或默认INFO）
    setup_logging(args.log_level or 'INFO')
    
    history_manager = MigrationHistoryManager()
    report_generator = ReportGenerator(history_manager)
    
    if args.list:
        # 列出最近的会话
        sessions = history_manager.get_recent_sessions(limit=20)
        if not sessions:
            logger.info("没有找到迁移会话记录")
            return
        
        print("\n最近的迁移会话:")
        print("-" * 80)
        print(f"{'会话ID':<25} {'开始时间':<20} {'状态':<10} {'成功/总数':<12} {'持续时间'}")
        print("-" * 80)
        
        for session in sessions:
            status = "已完成" if session.end_time else "进行中"
            duration = report_generator.format_duration(session.start_time, session.end_time)
            success_rate = f"{session.successful_images}/{session.total_images}"
            
            print(f"{session.session_id:<25} {session.start_time.strftime('%Y-%m-%d %H:%M:%S'):<20} "
                  f"{status:<10} {success_rate:<12} {duration}")
        
        return
    
    if args.summary:
        # 生成汇总报告
        summary_data = report_generator.generate_summary_report(days=args.days)
        output_dir = args.output or ".taskmaster/reports"
        os.makedirs(output_dir, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        if args.format in ["json", "both"]:
            json_file = os.path.join(output_dir, f"summary_report_{timestamp}.json")
            with open(json_file, 'w', encoding='utf-8') as f:
                json.dump(summary_data, f, indent=2, ensure_ascii=False)
            logger.info(f"JSON汇总报告已保存: {json_file}")
        
        if args.format in ["markdown", "both"]:
            md_file = os.path.join(output_dir, f"summary_report_{timestamp}.md")
            
            # 生成Markdown汇总报告
            md_lines = [
                "# 迁移汇总报告",
                "",
                f"**报告时间范围**: {summary_data['period']}",
                f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                "",
                "## 整体统计",
                "",
                f"- **总会话数**: {summary_data['total_sessions']}",
                f"- **总镜像数**: {summary_data['total_images']}",
                f"- **成功镜像数**: {summary_data['total_successful']}",
                f"- **成功率**: {summary_data['success_rate']}",
                f"- **总传输量**: {summary_data['total_bytes_formatted']}",
                "",
                "## 会话详情",
                "",
                "| 会话ID | 开始时间 | 持续时间 | 镜像数 | 成功率 | 传输量 |",
                "|--------|----------|----------|--------|--------|--------|"
            ]
            
            for session in summary_data['sessions']:
                md_lines.append(
                    f"| `{session['session_id']}` | {session['start_time']} | "
                    f"{session['duration']} | {session['total_images']} | "
                    f"{session['success_rate']} | {session['total_bytes_formatted']} |"
                )
            
            with open(md_file, 'w', encoding='utf-8') as f:
                f.write("\n".join(md_lines))
            logger.info(f"Markdown汇总报告已保存: {md_file}")
        
        return
    
    if not args.session:
        # 如果没有指定会话ID，显示最近的会话供选择
        sessions = history_manager.get_recent_sessions(limit=5)
        if not sessions:
            logger.error("没有找到迁移会话记录")
            sys.exit(1)
        
        logger.info("请指定会话ID，最近的会话:")
        for session in sessions:
            status = "已完成" if session.end_time else "进行中"
            duration = report_generator.format_duration(session.start_time, session.end_time)
            logger.info(f"  {session.session_id} - {session.start_time.strftime('%Y-%m-%d %H:%M:%S')} ({status}, {duration})")
        logger.info(f"\n使用方式: python {sys.argv[0]} report --session <会话ID>")
        sys.exit(1)
    
    # 生成指定会话的报告
    try:
        output_dir = args.output or ".taskmaster/reports"
        saved_files = report_generator.save_report(args.session, output_dir, args.format)
        
        logger.info(f"已为会话 {args.session} 生成报告:")
        for format_type, file_path in saved_files.items():
            logger.info(f"  {format_type.upper()}: {file_path}")
            
    except ValueError as e:
        logger.error(str(e))
        sys.exit(1)
    except Exception as e:
        logger.error(f"生成报告时发生错误: {e}")
        sys.exit(1)

def main():
    """CLI主入口函数"""
    parser = argparse.ArgumentParser(
        description='Harbor镜像迁移工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
使用示例:
  %(prog)s migrate                          # 执行镜像迁移（使用config.yaml）
  %(prog)s migrate -c my-config.yaml       # 使用指定配置文件迁移
  %(prog)s migrate --log-level DEBUG       # 使用DEBUG日志级别
  %(prog)s migrate --workers 10            # 使用10个并发工作线程
  %(prog)s update-deployment               # 更新Kubernetes部署
  %(prog)s generate-script                 # 仅生成Kubernetes更新脚本
  %(prog)s report --list                   # 列出最近的迁移会话
  %(prog)s report --session <ID>          # 生成指定会话的详细报告
  %(prog)s report --summary --days 7      # 生成最近7天的汇总报告
        '''
    )
    
    # 全局选项
    parser.add_argument('-c', '--config', default='config.yaml',
                       help='配置文件路径 (默认: config.yaml)')
    parser.add_argument('--log-level', choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
                       help='日志级别 (覆盖配置文件设置)')
    
    # 子命令
    subparsers = parser.add_subparsers(dest='command', help='可用命令')
    
    # migrate 子命令
    migrate_parser = subparsers.add_parser('migrate', help='执行镜像迁移')
    migrate_parser.add_argument('-w', '--workers', type=int, default=5,
                               help='并发工作线程数 (默认: 5)')
    migrate_parser.add_argument('--no-k8s-script', action='store_true',
                               help='不自动生成Kubernetes更新脚本')
    migrate_parser.set_defaults(func=cmd_migrate)
    
    # update-deployment 子命令
    update_parser = subparsers.add_parser('update-deployment', help='更新Kubernetes部署')
    update_parser.set_defaults(func=cmd_update_deployment)
    
    # generate-script 子命令
    script_parser = subparsers.add_parser('generate-script', help='生成Kubernetes更新脚本')
    script_parser.set_defaults(func=cmd_generate_script)
    
    # report 子命令
    report_parser = subparsers.add_parser('report', help='生成迁移报告')
    report_parser.add_argument('-s', '--session', 
                              help='指定会话ID生成报告')
    report_parser.add_argument('-l', '--list', action='store_true',
                              help='列出最近的迁移会话')
    report_parser.add_argument('-f', '--format', choices=['json', 'markdown', 'both'], 
                              default='markdown', help='报告格式 (默认: markdown)')
    report_parser.add_argument('-o', '--output', 
                              help='报告输出目录 (默认: .taskmaster/reports)')
    report_parser.add_argument('--summary', action='store_true',
                              help='生成汇总报告')
    report_parser.add_argument('--days', type=int, default=30,
                              help='汇总报告的天数范围 (默认: 30)')
    report_parser.set_defaults(func=cmd_report)
    
    # 解析参数
    args = parser.parse_args()
    
    # 如果没有指定子命令，默认执行migrate
    if not args.command:
        args.command = 'migrate'
        args.func = cmd_migrate
        # 为migrate添加默认属性
        args.workers = 5
        args.no_k8s_script = False
    
    # 执行对应的命令
    try:
        args.func(args)
    except KeyboardInterrupt:
        logger.info("用户中断操作")
        sys.exit(1)
    except Exception as e:
        logger.error(f"执行命令时发生错误: {e}")
        sys.exit(1)

# 旧的实现已移动到src/migrator.py

if __name__ == "__main__":
    main() 