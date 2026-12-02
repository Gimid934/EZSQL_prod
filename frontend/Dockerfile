FROM nginx:stable-alpine

COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY frontend/*.html frontend/*.css frontend/*.js /usr/share/nginx/html/
# Browser requests use nginx on the same origin; the Docker service name is internal.
RUN sed -i 's|content="http://127.0.0.1:8000"|content=""|' /usr/share/nginx/html/index.html

EXPOSE 80
