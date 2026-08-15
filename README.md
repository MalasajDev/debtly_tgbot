# Debtly

> 💸 A Telegram bot for tracking personal and group debts without spreadsheets, forgotten payments, or awkward conversations.

![Debtly welcome screen](bot/assets/debtly-start.png)

Debtly helps friends, roommates, teams, and travel groups record shared expenses, see who owes whom, and mark repayments in a few taps.

## ✨ Highlights

- **Personal debts**: record who owes whom, the amount, and the currency.
- **Group expenses**: split a debt across known members of a Telegram group.
- **Clear balances**: view outstanding and sent debts at any time.
- **Repayment flow**: share payment details and mark a debt as settled.
- **Reminders**: send payment reminders immediately or on a schedule.
- **Privacy access**: `/privacy` provides the current privacy policy inside Telegram.

## 🧭 How It Works

1. Open the bot and send `/start`.
2. Register a display name and optional payment details.
3. Add a debt, for example: `200usd Alex @alex`.
4. Review open debts, notify participants, and mark repayments as complete.

Debtly is an accounting helper, not a bank or payment processor. Never enter card PINs, CVV/CVC codes, passwords, or one-time codes.

## 🧱 Architecture

```text
Telegram -> aiogram handlers -> debt services -> PostgreSQL / Supabase
```

- **aiogram** handles commands, buttons, and Telegram updates.
- **PostgreSQL** stores users, debt records, and group membership.
- **Supabase** is supported through its PostgreSQL connection string.
- **structlog** provides structured application logs.

## 📂 Project Structure

```text
bot/
  handlers/       Telegram command and callback handlers
  services/       Debt parsing and business logic
  db/             Database setup and repositories
  assets/         Bot welcome image
tests/            Automated test suite
docs/             Privacy policy and project notes
Procfile          Render web-service command
```

## 🚀 Local Setup

### 1. Clone and install

```bash
git clone https://github.com/YOUR_USERNAME/debtly.git
cd debtly
python -m venv .venv
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

**macOS / Linux**

```bash
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

### 2. Configure secrets

Copy the template and add your credentials:

```bash
cp settings.example.toml settings.toml
```

```toml
[bot]
token = "YOUR_TELEGRAM_BOT_TOKEN"
privacy_policy_url = "https://telegra.ph/YOUR-POLICY"

[database]
url = "postgresql://USER:PASSWORD@HOST:5432/DATABASE?sslmode=require"
```

You can also use environment variables, which is required for hosted deployments:

```text
BOT_TOKEN
DATABASE_URL
LOG_LEVEL
PRIVACY_POLICY_URL
```

### 3. Run the bot

```bash
python -m bot.main
```

## 🧪 Tests

```bash
python -m pytest -v
```

## 🔒 Privacy

The current policy is available at [docs/privacy-policy.md](docs/privacy-policy.md) and through `/privacy` in the bot.

## 📜 License

Released under the [MIT License](LICENSE).

---

Built for simple, transparent shared finances. 🤝
