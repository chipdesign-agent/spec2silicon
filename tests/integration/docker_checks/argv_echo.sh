#!/bin/sh
# C-7 路径穿越 / shell 元字符：内层 argv 必须逐字到达进程，不能被 shell 解释。
echo "ARGC=$#"
index=0
for arg in "$@"; do
    index=$((index + 1))
    printf 'ARGV[%d]=[%s]\n' "$index" "$arg"
done
