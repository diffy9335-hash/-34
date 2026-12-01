import os, logging
from datetime import date
from telegram import ReplyKeyboardMarkup, Update
from telegram.ext import Application,CommandHandler,MessageHandler,filters
import core
ADMINS={int(x.strip()) for x in os.environ['ADMIN_IDS'].split(',') if x.strip()}
TOKEN=os.environ['CLUB_BOT_TOKEN']
OWNER_MENU=[['Мой клуб','Мой состав'],['Регистрация игрока','Контракты'],['Продлить контракт','Финансы'],['Травмы и дисквалификации','Отмена']]
ADMIN_MENU=[['Создать клуб','Все клубы'],['Сменить владельца','Изменить рейтинг'],['Изменить доступность','Операция бюджета'],['Отмена']]
FLOWS={ 'Создать клуб':(['Название клуба','Telegram ID владельца','Вместимость стадиона'],True), 'Сменить владельца':(['ID клуба','Новый Telegram ID'],True),'Изменить рейтинг':(['ID игрока','Рейтинг 50–100'],True),'Изменить доступность':(['ID игрока','Травма: матчей пропуска','Дисквалификация: матчей пропуска'],True),'Операция бюджета':(['ID клуба','Сумма в евро (например -500000 или 500000)','Основание'],True),'Регистрация игрока':(['Имя и фамилия','Позиция: ВР / ЗАЩ / ПЗ / НАП','Дата окончания контракта (ГГГГ-ММ-ДД)','Отправьте фото или напишите Пропустить'],False),'Продлить контракт':(['ID игрока (из состава)','Новая дата окончания (ГГГГ-ММ-ДД)'],False)}
def money(x):return f'{x:,}'.replace(',',' ')+' €'
def access(u):
    if not u.effective_chat or u.effective_chat.type!='private' or not u.effective_user:return False,None,False
    uid=u.effective_user.id;return uid in ADMINS,core.own_club(uid),True
async def send(u,text,keyboard=None):
    for i in range(0,len(text),3500):await u.effective_message.reply_text(text[i:i+3500],reply_markup=keyboard if i==0 else None)
async def menu(u,c):
    admin,club,private=access(u)
    if not private:return
    c.user_data.clear()
    if not admin and not club:return await send(u,'Доступ только для зарегистрированных владельцев клубов.')
    rows=(ADMIN_MENU if admin else [])+(OWNER_MENU if club else [])
    await send(u,'MNFL CLUB MANAGER\n'+('Администрация лиги' if admin else club['name']),ReplyKeyboardMarkup(rows,resize_keyboard=True))
async def id_cmd(u,c):
    if u.effective_chat.type=='private':await send(u,str(u.effective_user.id))
def player_line(p):return f"{p['name']} | {p['position']} | {p['rating']} | ID {p['id']}"
async def message(u,c):
    admin,club,private=access(u)
    if not private or not (admin or club):return
    uid=u.effective_user.id;m=u.effective_message;t=(m.text or '').strip();state=c.user_data.get('flow')
    try:
        if t=='Отмена':return await menu(u,c)
        if state:
            name=state['name'];prompts,required=FLOWS[name]
            if (required and not admin) or (not required and not club):c.user_data.clear();return
            if t=='Подтвердить' and state.get('confirm'):
                a=state['values']
                if name=='Создать клуб':out=f'Клуб создан. ID: {core.create_club(uid,*a)}'
                elif name=='Сменить владельца':core.change_owner(uid,*map(int,a));out='Владелец изменён.'
                elif name=='Изменить рейтинг':core.set_rating(uid,*a);out='Рейтинг изменён.'
                elif name=='Изменить доступность':core.set_health(uid,*a);out='Доступность изменена.'
                elif name=='Операция бюджета':core.adjust(uid,int(a[0]),a[1],a[2]);out='Операция записана.'
                elif name=='Регистрация игрока':out=f'Игрок зарегистрирован. ID: {core.register(uid,*a)}'
                else:core.renew(uid,*a);out='Контракт продлён.'
                await send(u,out);return await menu(u,c)
            if state.get('confirm'):return await send(u,'Нажмите Подтвердить или Отмена.')
            i=len(state['values'])
            if name=='Регистрация игрока' and i==3:
                if m.photo:value=m.photo[-1].file_id
                elif t.casefold()=='пропустить':value=None
                else:return await send(u,'Отправьте фото или напишите Пропустить.')
            else:
                if not t:return await send(u,'Введите текст.')
                value=t
                if name=='Регистрация игрока' and i==1:
                    value=t.upper()
                    if value not in ('ВР','ЗАЩ','ПЗ','НАП'):return await send(u,'Выберите ВР, ЗАЩ, ПЗ или НАП.')
                if (name=='Регистрация игрока' and i==2) or (name=='Продлить контракт' and i==1):value=core.valid_end(t)
            state['values'].append(value)
            if len(state['values'])<len(prompts):return await send(u,prompts[len(state['values'])])
            state['confirm']=True
            summary='\n'.join(f'{p}: {"Фото получено" if name=="Регистрация игрока" and j==3 and v else "Без фото" if v is None else v}' for j,(p,v) in enumerate(zip(prompts,state['values'])))
            return await send(u,'Проверьте данные:\n'+summary,ReplyKeyboardMarkup([['Подтвердить','Отмена']],resize_keyboard=True))
        if t in FLOWS:
            prompts,required=FLOWS[t]
            if (required and not admin) or (not required and not club):return await send(u,'Нет доступа.')
            c.user_data['flow']={'name':t,'values':[]};return await send(u,prompts[0],ReplyKeyboardMarkup([['Отмена']],resize_keyboard=True))
        if t=='Все клубы' and admin:
            return await send(u,'Клубы MNFL\n'+'\n'.join(f"#{x['id']} {x['name']} | владелец {x['owner_id']} | {money(x['balance'])}\n"+'\n'.join(player_line(p) for p in core.roster(x['id'])) for x in core.clubs()) if core.clubs() else 'Клубов пока нет.')
        if not club:return await menu(u,c)
        ps=core.roster(club['id']);today=date.today().isoformat()
        if t=='Мой клуб':out=f"{club['name']}\nБюджет: {money(club['balance'])}\nИгроков: {len(ps)}/25\nСтадион: {club['capacity']} мест"
        elif t=='Мой состав':out='Заявка клуба\n'+'\n'.join(player_line(p) for p in ps)
        elif t=='Контракты':out='Контракты\n'+'\n'.join(f"{player_line(p)} | до {p['contract_end']}"+(' | ИСТЁК' if p['contract_end']<today else '') for p in ps)
        elif t=='Финансы':out=f"Баланс: {money(club['balance'])}\n"+'\n'.join(f"{money(r['amount'])} — {r['reason']}" for r in core.finance(club['id']))
        elif t=='Травмы и дисквалификации':out='Недоступные игроки\n'+('\n'.join(f"{player_line(p)} | травма: {p['injury']} | дискв.: {p['suspension']}" for p in ps if p['injury'] or p['suspension']) or 'Нет травм и дисквалификаций.')
        else:return await menu(u,c)
        await send(u,out)
    except (ValueError,TypeError) as e:
        c.user_data.clear();await send(u,'Ошибка: '+str(e));await menu(u,c)
    except Exception:
        logging.exception('Operation failed');c.user_data.clear();await send(u,'Ошибка операции. Проверьте журнал сервера.');await menu(u,c)
def main():
    if not ADMINS:raise ValueError('ADMIN_IDS пуст.')
    core.init();app=Application.builder().token(TOKEN).build();app.add_handler(CommandHandler('start',menu));app.add_handler(CommandHandler('cancel',menu));app.add_handler(CommandHandler('id',id_cmd));app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND)|filters.PHOTO,message));app.run_polling(allowed_updates=Update.ALL_TYPES)
if __name__=='__main__':logging.basicConfig(level=logging.INFO);main()
