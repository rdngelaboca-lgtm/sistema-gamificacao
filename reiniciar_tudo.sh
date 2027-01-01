#!/bin/bash

echo "🔄 Iniciando reinicialização geral do sistema de Gamificação..."

# 1. Reiniciar o Bot - só se ele estiver ligado no sistema.
# [GAMIFICAÇÃO DESLIGADA 01/2027] o bot foi tirado com "sudo systemctl disable --now gamificacao-bot.service";
# para voltar: GAMIFICACAO_ATIVA = True no config.py e "sudo systemctl enable --now gamificacao-bot.service".
if systemctl is-enabled --quiet gamificacao-bot.service 2>/dev/null || systemctl is-active --quiet gamificacao-bot.service 2>/dev/null; then
    echo "1. Reiniciando gamificacao-bot..."
    sudo systemctl restart gamificacao-bot.service
else
    echo "1. gamificacao-bot está desligado (gamificação desligada): pulando."
fi

# 2. Reiniciar o Agendador Principal
echo "2. Reiniciando gamificacao-agendador..."
sudo systemctl restart gamificacao-agendador.service

# 3. Reiniciar a API
echo "3. Reiniciando gamificacao-api..."
sudo systemctl restart gamificacao-api.service

# 4. Reiniciar o Agendador de Lembretes
echo "4. Reiniciando agendador_lembretes..."
sudo systemctl restart agendador_lembretes.service

# 5. Reiniciar o Nginx (Servidor Web)
echo "5. Reiniciando Nginx..."
sudo systemctl restart nginx

echo "✅ Sucesso! Todos os serviços foram reiniciados."