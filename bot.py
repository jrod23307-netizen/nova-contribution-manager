import os, re, sqlite3, asyncio
from decimal import Decimal
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
load_dotenv()
TOKEN=os.environ['DISCORD_TOKEN']
PATH=os.getenv('DB_PATH','nova-contributions.db')
os.makedirs(os.path.dirname(os.path.abspath(PATH)),exist_ok=True)
db=sqlite3.connect(PATH)
db.executescript('''CREATE TABLE IF NOT EXISTS config(guild INTEGER PRIMARY KEY, channel INTEGER, message INTEGER, wipe INTEGER DEFAULT 1); CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, guild INTEGER, wipe INTEGER, user INTEGER, amount INTEGER, actor INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);''')
lock=asyncio.Lock()
STAFF={'Leader','Co Leader','Officer'}
def staff(i): return i.guild is not None and (i.user.guild_permissions.administrator or any(r.name in STAFF for r in i.user.roles))
def config(g):
    db.execute('INSERT OR IGNORE INTO config(guild) VALUES(?)',(g,)); db.commit()
    return db.execute('SELECT channel,message,wipe FROM config WHERE guild=?',(g,)).fetchone()
def rankings(g,w): return db.execute('SELECT user,SUM(amount) AS total FROM entries WHERE guild=? AND wipe=? GROUP BY user HAVING total>0 ORDER BY total DESC,user',(g,w)).fetchall()
def money(n): return f'${n:,}'
def parse(s):
    s=s.strip().lower().replace(',','').replace('$','')
    m=re.fullmatch(r'(\d{1,12}(?:\.\d{1,3})?)([kmb]?)',s)
    if not m: raise ValueError('Enter an amount like 500k or 1.5m.')
    n=Decimal(m[1])*{'':1,'k':1000,'m':1000000,'b':1000000000}[m[2]]
    if n!=int(n) or not 0<n<=10**12: raise ValueError('Enter a whole dollar amount between 1 and 1 trillion.')
    return int(n)
def embed(g):
    _,_,w=config(g); rows=rankings(g,w)
    e=discord.Embed(title='NOVA | Clan Contributions',description='Record your in-game contributions to NOVA this wipe.',color=0x5865F2)
    e.add_field(name='Total contributed',value=money(sum(n for _,n in rows))); e.add_field(name='Contributors',value=str(len(rows)))
    e.add_field(name='Weekly leaderboard',value='\n'.join(f'**{j}.** <@{u}> — **{money(n)}**' for j,(u,n) in enumerate(rows[:10],1)) or 'No contributions yet.',inline=False)
    e.set_footer(text=f'Wipe #{w:02d} • Contributions count instantly'); return e
async def refresh(g):
    c,m,_=config(g)
    if not c or not m: return False
    try:
        channel=bot.get_channel(c) or await bot.fetch_channel(c)
        msg=await channel.fetch_message(m)
        await msg.edit(embed=embed(g),view=Panel(),allowed_mentions=discord.AllowedMentions.none()); return True
    except discord.HTTPException: return False
class Contribution(discord.ui.Modal,title='Submit a contribution'):
    amount=discord.ui.TextInput(label='Amount contributed ($)',placeholder='500k or 1.5m',max_length=30)
    def __init__(self,w): super().__init__(); self.w=w
    async def on_submit(self,i):
        try: n=parse(str(self.amount))
        except ValueError as e: return await i.response.send_message(str(e),ephemeral=True)
        await i.response.defer(ephemeral=True)
        async with lock:
            g=i.guild_id; _,_,w=config(g)
            if w!=self.w: return await i.followup.send('Wipe changed. Open the panel again.',ephemeral=True)
            db.execute('INSERT INTO entries(guild,wipe,user,amount,actor) VALUES(?,?,?,?,?)',(g,w,i.user.id,n,i.user.id)); db.commit()
            ok=await refresh(g)
        await i.followup.send(f'Recorded {money(n)}.'+(' Panel could not refresh; staff can run /refresh_panel.' if not ok else ''),ephemeral=True)
class Panel(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label='Contribute',style=discord.ButtonStyle.success,custom_id='nova:contribute:v1')
    async def contribute(self,i,b): await i.response.send_modal(Contribution(config(i.guild_id)[2]))
    @discord.ui.button(label='My Contributions',style=discord.ButtonStyle.secondary,custom_id='nova:mine:v1')
    async def mine(self,i,b):
        rows=rankings(i.guild_id,config(i.guild_id)[2]); found=next(((j,n) for j,(u,n) in enumerate(rows,1) if u==i.user.id),None)
        await i.response.send_message(f'Total: **{money(found[1])}** | Rank #{found[0]}' if found else 'No contributions this wipe.',ephemeral=True)
    @discord.ui.button(label='Leaderboard',style=discord.ButtonStyle.primary,custom_id='nova:board:v1')
    async def board(self,i,b): await show_board(i,config(i.guild_id)[2])
async def show_board(i,w):
    import io
    rows=rankings(i.guild_id,w)
    lines=[f'{j}. {i.guild.get_member(u).display_name if i.guild.get_member(u) else u} — {money(n)}' for j,(u,n) in enumerate(rows,1)]
    await i.response.send_message(f'Wipe #{w} • {len(rows)} contributors • {money(sum(n for _,n in rows))}',file=discord.File(io.BytesIO(('\n'.join(lines) or 'No contributions').encode()),filename=f'wipe-{w}.txt'),ephemeral=True)
class Bot(commands.Bot):
    async def setup_hook(self): self.add_view(Panel()); await self.tree.sync()
bot=Bot(command_prefix='!',intents=discord.Intents.default())
@bot.tree.command(description='Create or refresh the permanent contribution panel')
@app_commands.guild_only()
async def panel(i:discord.Interaction):
    if not staff(i): return await i.response.send_message('Officer permission required.',ephemeral=True)
    await i.response.defer(ephemeral=True)
    async with lock:
        if await refresh(i.guild_id): return await i.followup.send('Existing panel refreshed.',ephemeral=True)
        msg=await i.channel.send(embed=embed(i.guild_id),view=Panel(),allowed_mentions=discord.AllowedMentions.none())
        db.execute('UPDATE config SET channel=?,message=? WHERE guild=?',(i.channel_id,msg.id,i.guild_id)); db.commit()
    await i.followup.send('Panel created.',ephemeral=True)
@bot.tree.command(description='Refresh the contribution panel')
@app_commands.guild_only()
async def refresh_panel(i:discord.Interaction):
    if not staff(i): return await i.response.send_message('Officer permission required.',ephemeral=True)
    await i.response.defer(ephemeral=True)
    async with lock: ok=await refresh(i.guild_id)
    await i.followup.send('Panel refreshed.' if ok else 'Panel unavailable. Run /panel.',ephemeral=True)
@bot.tree.command(description='Start a new wipe; type RESET to confirm')
@app_commands.guild_only()
async def reset_wipe(i:discord.Interaction,confirmation:str):
    if not staff(i): return await i.response.send_message('Officer permission required.',ephemeral=True)
    if confirmation!='RESET': return await i.response.send_message('Type RESET to confirm.',ephemeral=True)
    await i.response.defer(ephemeral=True)
    async with lock:
        config(i.guild_id); db.execute('UPDATE config SET wipe=wipe+1 WHERE guild=?',(i.guild_id,)); db.commit(); ok=await refresh(i.guild_id)
    await i.followup.send('New wipe started. Previous records retained.'+(' Run /panel to restore the panel.' if not ok else ''),ephemeral=True)
@bot.tree.command(description='Correct a contribution using a positive or negative whole dollar amount')
@app_commands.guild_only()
async def adjust(i:discord.Interaction,member:discord.Member,amount:int):
    if not staff(i): return await i.response.send_message('Officer permission required.',ephemeral=True)
    await i.response.defer(ephemeral=True)
    async with lock:
        g=i.guild_id; w=config(g)[2]; current=dict(rankings(g,w)).get(member.id,0)
        if not amount or abs(amount)>10**12 or current+amount<0: return await i.followup.send('Invalid adjustment.',ephemeral=True)
        db.execute('INSERT INTO entries(guild,wipe,user,amount,actor) VALUES(?,?,?,?,?)',(g,w,member.id,amount,i.user.id)); db.commit(); ok=await refresh(g)
    await i.followup.send(f'New total: {money(current+amount)}.'+(' Panel refresh failed.' if not ok else ''),ephemeral=True)
@bot.tree.command(description='View a previous wipe leaderboard')
@app_commands.guild_only()
async def history(i:discord.Interaction,wipe:int):
    if not staff(i): return await i.response.send_message('Officer permission required.',ephemeral=True)
    if not 1<=wipe<=config(i.guild_id)[2]: return await i.response.send_message('Invalid wipe number.',ephemeral=True)
    await show_board(i,wipe)
@bot.tree.command(description='Export contribution transaction logs for a wipe')
@app_commands.guild_only()
async def logs(i:discord.Interaction,wipe:int=0):
    if not staff(i): return await i.response.send_message('Officer permission required.',ephemeral=True)
    import csv,io
    w=wipe or config(i.guild_id)[2]; out=io.StringIO(); writer=csv.writer(out); writer.writerow(['id','user_id','amount','actor_id','created_utc']); writer.writerows(db.execute('SELECT id,user,amount,actor,created FROM entries WHERE guild=? AND wipe=? ORDER BY id',(i.guild_id,w)))
    await i.response.send_message(file=discord.File(io.BytesIO(out.getvalue().encode()),filename=f'contributions-{w}.csv'),ephemeral=True)
bot.run(TOKEN)
