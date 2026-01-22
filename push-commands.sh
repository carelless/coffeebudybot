git status
git add .
git commit -m "Your commit message"
git remote -v
# если нет нужного remote:
# git remote add origin https://github.com/USER/REPO.git
# или (если у вас remote 'amvera'):
# git remote add amvera <REMOTE_URL>

# рекомендованный push с установкой upstream (один раз)
git push -u origin main

# либо если нужно в remote 'amvera'
git push -u amvera main

# если нужно принудительно (опасно — осторожно)
# git push --force-with-lease origin main
