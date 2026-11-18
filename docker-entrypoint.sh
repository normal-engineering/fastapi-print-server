#!/bin/sh
set -eu

mkdir -p /run/cups /var/spool/cups /var/spool/testprint /var/cache/cups /var/log/cups

cupsd

i=0
while [ ! -S /run/cups/cups.sock ]; do
  i=$((i + 1))
  if [ "$i" -gt 50 ]; then
    echo "CUPS did not start" >&2
    exit 1
  fi
  sleep 0.1
done

if ! lpstat -p TestPrinter >/dev/null 2>&1; then
  lpadmin -p TestPrinter -E -v file:/var/spool/testprint/last-job -m raw
  cupsenable TestPrinter
  cupsaccept TestPrinter
  lpadmin -d TestPrinter
fi

exec gunicorn app:app \
  --workers 2 \
  --worker-class uvicorn.workers.UvicornWorker \
  --bind 0.0.0.0:6000 \
  --worker-tmp-dir /dev/shm
