#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "🔄 Pulling latest changes from GitHub..."
git pull origin main

echo "📦 Updating package & dependencies..."
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -e . -q

echo "✅ Verifying Coins.ph connection & config..."
.venv/bin/jc-trading-ai check-coinsph

echo "🚀 Update complete! Cron will use the updated code on the next run."