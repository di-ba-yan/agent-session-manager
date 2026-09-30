.PHONY: help install dev frontend backend build clean

help:
	@echo "可用命令："
	@echo "  make install   安装前端和后端依赖"
	@echo "  make dev       同时启动前后端"
	@echo "  make frontend  仅启动前端"
	@echo "  make backend   仅启动后端"
	@echo "  make build     构建前端生产版本"
	@echo "  make clean     清理前端构建产物"

install:
	pnpm install
	pnpm --dir frontend install
	uv sync --directory backend

dev:
	pnpm dev

frontend:
	pnpm --dir frontend dev

backend:
	uv run --directory backend run.py

build:
	pnpm build

clean:
	rm -rf frontend/dist
