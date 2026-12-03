"""Read-only connection check. Never print request URLs, tokens or raw errors."""
import os
import re
import sys
import httpx
from .local_env import load_local_env

def main():
    load_local_env()
    token = os.getenv('BOT_TOKEN', '')
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
        print('Токен отсутствует или имеет неверный формат. Значение не выведено.')
        return 1
    try:
        with httpx.Client(timeout=15) as client:
            response = client.post('https://api.telegram.org/bot'+token+'/getMe')
            if response.status_code != 200:
                print('Telegram отклонил токен. HTTP', response.status_code)
                return 1
            bot = response.json().get('result', {})
            expected = os.getenv('BOT_USERNAME', '').lstrip('@')
            if not expected or bot.get('username', '').lower() != expected.lower():
                print('Токен принадлежит другому боту. Настройки не изменены.')
                return 1
            response = client.post('https://api.telegram.org/bot'+token+'/getWebhookInfo')
            if response.status_code != 200:
                print('Бот подтверждён, но состояние подключения получить не удалось.')
                return 1
            info = response.json().get('result', {})
            print('Токен действителен. Бот: @'+bot['username'])
            print('Активное webhook подключение:', 'есть' if info.get('url') else 'нет')
            print('Ожидающих обновлений:', info.get('pending_update_count', 0))
            print('Проверка выполнена без отправки сообщений и изменения настроек Telegram.')
            return 0
    except Exception:
        print('Не удалось соединиться с Telegram. Токен и детали запроса не выведены.')
        return 2

if __name__ == '__main__':
    sys.exit(main())
