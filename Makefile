FRONTEND_PORT ?= 5055
BACKEND_PORT ?= 8055

.PHONY: help install dev frontend backend build clean

help:
	@echo "可用命令："
	@echo "  make install   安装前端和后端依赖"
	@echo "  make dev       同时启动前后端（前端 $(FRONTEND_PORT)，后端 $(BACKEND_PORT)）"
	@echo "  make frontend  仅启动前端（端口 $(FRONTEND_PORT)）"
	@echo "  make backend   仅启动后端（端口 $(BACKEND_PORT)）"
	@echo "  make build     构建前端生产版本"
	@echo "  make clean     清理前端构建产物"

install:
	pnpm install
	pnpm --dir frontend install
	uv sync --directory backend

dev:
	pnpm exec concurrently "BACKEND_PORT=$(BACKEND_PORT) pnpm --dir frontend dev -- --port $(FRONTEND_PORT)" "BACKEND_PORT=$(BACKEND_PORT) uv run --directory backend run.py"

frontend:
	BACKEND_PORT=$(BACKEND_PORT) pnpm --dir frontend dev -- --port $(FRONTEND_PORT)

backend:
	BACKEND_PORT=$(BACKEND_PORT) uv run --directory backend run.py

build:
	pnpm build

clean:
	rm -rf frontend/dist
