#!/usr/bin/env bash
# 另一台 MySQL（cda-storage-mysql，6 小时前 Exited 127）里是否还留着以前的设计数据。
set -uo pipefail

echo "== 退出原因（最后 12 行日志）=="
docker logs --tail 12 cda-storage-mysql 2>&1 | tail -12

echo
echo "== 配置：库名与数据卷 =="
docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' cda-storage-mysql | grep -E '^MYSQL_' | sed 's/PASSWORD=.*/PASSWORD=***/'
docker inspect -f '{{range .Mounts}}{{println .Type " " .Name " -> " .Destination}}{{end}}' cda-storage-mysql

echo
echo "== 该容器有没有挂到当前在跑的 mysql（同卷？）=="
docker inspect -f '{{range .Mounts}}{{println .Name}}{{end}}' cda-uni-mysql-772f73a2605c
