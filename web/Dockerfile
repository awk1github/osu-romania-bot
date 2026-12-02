# The osu!Romania website: static files served by nginx.
FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html player.html rules.html tournaments.html /usr/share/nginx/html/
COPY assets /usr/share/nginx/html/assets
EXPOSE 80
