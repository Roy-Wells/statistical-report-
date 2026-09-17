#!/bin/zsh

set -e

SCRIPT_DIR="${0:A:h}"
cd "$SCRIPT_DIR"

PYTHON_BIN="/opt/anaconda3/bin/python3.12"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python3.12 || true)"
fi
if [[ -z "$PYTHON_BIN" ]]; then
  echo "未找到 Python 3.12，请先安装 Python 3.12。"
  read "?按回车键退出..."
  exit 1
fi

if [[ ! -x ".venv/bin/python" ]]; then
  "$PYTHON_BIN" -m venv .venv
  .venv/bin/pip install -e 'backend[dev]'
fi

if [[ ! -d "ui-prototype/node_modules" ]]; then
  (cd ui-prototype && npm install)
fi

export DATA_DIR="$SCRIPT_DIR/backend/data"
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 &
API_PID=$!

cleanup() {
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo ""
echo "指标分析与快速报表平台正在启动："
echo "  网站：http://localhost:3000"
echo "  接口说明：http://127.0.0.1:8000/docs"
echo ""
echo "管理员：admin / Admin@123"
echo "报表设计者：designer / Designer@123"
echo "普通查看者：viewer / Viewer@123"
echo "南昌市填报员：nanchang_payroll / Payroll@123"
echo ""

(cd ui-prototype && npm run dev)
