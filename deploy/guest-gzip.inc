# 仅供前端静态代理和公开统计使用，不要在整个 API 或 HTTPS 服务上开启。
gzip on;
gzip_vary on;
gzip_comp_level 4;
gzip_min_length 512;
gzip_types application/javascript text/javascript text/css image/svg+xml application/json;
