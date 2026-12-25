FROM python:3.13-alpine

# Journaux affichés tout de suite, base de données dans le volume.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SUPERVISION_BASE=/donnees/supervision.db

# Le serveur ne tourne pas en root ; il ne peut écrire que dans /donnees.
RUN adduser -D -H -u 10001 supervision \
    && mkdir /donnees \
    && chown supervision:supervision /donnees

WORKDIR /app
COPY *.py ./
COPY web ./web

USER supervision
EXPOSE 8000/tcp 5005/udp

# Équivalent de Ctrl+C : le serveur enregistre l'état des robots avant de s'arrêter.
STOPSIGNAL SIGINT

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s \
    CMD wget -q -O /dev/null http://127.0.0.1:8000/connexion || exit 1

CMD ["python", "serveur.py", "--hote", "0.0.0.0"]
