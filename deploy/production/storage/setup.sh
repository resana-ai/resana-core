#!/bin/sh
# Run privately on the S3 network. Supply one application login per bucket.
set -eu
umask 077
export MC_CONFIG_DIR=/dev/shm/mc
until mc ready store >/dev/null 2>&1; do sleep 3; done
for bucket in ahanroba niroo pazira sohbat; do
  case "$bucket" in
    ahanroba) password=$AHANROBA_STORAGE ;;
    niroo) password=$NIROO_STORAGE ;;
    pazira) password=$PAZIRA_STORAGE ;;
    sohbat) password=$SOHBAT_STORAGE ;;
  esac
  if ! mc stat "store/$bucket" >/dev/null 2>&1; then
    if [ "$bucket" = pazira ]; then
      mc mb --with-lock store/pazira
    else
      mc mb "store/$bucket"
    fi
  fi
  mc encrypt set sse-s3 "store/$bucket"
  mc anonymous set none "store/$bucket"
  policy="resana-$bucket"
  lock=""
  if [ "$bucket" = pazira ]; then
    lock=',"s3:GetObjectRetention","s3:PutObjectRetention","s3:GetObjectVersion","s3:GetBucketObjectLockConfiguration"'
  fi
  cat > /dev/shm/grants.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:GetBucketLocation","s3:ListBucket","s3:ListBucketMultipartUploads","s3:ListMultipartUploadParts","s3:AbortMultipartUpload","s3:GetObject","s3:PutObject","s3:DeleteObject"$lock],"Resource":["arn:aws:s3:::$bucket","arn:aws:s3:::$bucket/*"]}]}
EOF
  mc admin policy create store "$policy" /dev/shm/grants.json
  if ! mc admin user info store "$policy" >/dev/null 2>&1; then
    mc admin user add store "$policy" "$password" >/dev/null
  fi
  if ! mc admin user info store "$policy" | grep -F 'PolicyName:' | grep -qw "$policy"; then
    mc admin policy attach store "$policy" --user "$policy"
  fi
  echo "$bucket provisioned"
done
