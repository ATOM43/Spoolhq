#!/bin/sh
check() { test -n "$1"; }

deploy() {
  check "$1"
  echo "deploying $1"
}

deploy "$@"
