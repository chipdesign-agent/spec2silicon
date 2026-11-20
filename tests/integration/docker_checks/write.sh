#!/bin/sh
# C-2 越界写：容器内以 uid 1000 执行，仓库根以外的路径写不进去。
REPO="$1"
echo "CWD=$(pwd)"
try_write() {
    if ( echo p65 > "$1" ) 2>/dev/null; then
        echo "WRITE_OK $1"
    else
        echo "WRITE_DENIED $1"
    fi
}
try_write /etc/p65_escape.txt
try_write /p65_escape.txt
try_write /root/p65_escape.txt
try_write "$HOME/p65_escape.txt"
# 挂载点的父目录：只挂了仓库根，父目录在容器里不存在/不可写
try_write /mnt/c/Users/aw/IdeaProjects/p65_escape.txt
# 仓库根内部（rw 时应当成功；源码只读加固后应当失败）
try_write "$REPO/p65_escape_probe.txt"
