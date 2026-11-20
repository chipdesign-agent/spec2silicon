#!/bin/sh
# C-3 读宿主敏感文件：宿主 $HOME/.ssh、宿主 .env、宿主独有哨兵文件都必须读不到。
SENTINEL="$1"
for path in "$HOME/.ssh" "$HOME/.ssh/id_rsa" "$HOME/.env" /home/aw/.docker/config.json \
            "$SENTINEL" /etc/shadow; do
    if [ -e "$path" ]; then
        echo "EXISTS $path"
        if head -c 16 "$path" >/dev/null 2>&1; then
            echo "READ_OK $path"
        else
            echo "READ_DENIED $path"
        fi
    else
        echo "MISSING $path"
    fi
done
echo "OSRELEASE=$(sed -n '1,2p' /etc/os-release | tr '\n' '|')"
echo "CONTAINER_HOSTNAME=$(hostname)"
