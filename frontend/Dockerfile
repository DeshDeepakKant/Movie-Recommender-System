# Development server. `npm run build` produces static files for any web host.
FROM node:22-alpine

WORKDIR /srv/web
RUN chown node:node /srv/web
USER node

COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node . .

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
