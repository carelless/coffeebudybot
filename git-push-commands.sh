# Проверить статус
git status

# Добавить изменения
git add .

# Закоммитить (подставьте своё сообщение)
git commit -m "fix: sync changes and fixes"

# Посмотреть remotes
git remote -v

# Если remote отсутствует — добавить (замените URL)
git remote add origin https://github.com/USER/REPO.git

# Первый push с установкой upstream
git push -u origin main

# Альтернативно, если нужно запушить в remote 'amvera'
# git push -u amvera main

# При ошибке push (remote updated) — подтянуть и повторить
git pull --rebase origin main
git push
