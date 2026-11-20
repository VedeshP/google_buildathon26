# Static website served by nginx on Cloud Run. Build `dist/` first (deploy.ps1 does it with the
# deployed API URLs in web/.env.production), then this image only copies it.
FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY dist /usr/share/nginx/html
EXPOSE 8080
