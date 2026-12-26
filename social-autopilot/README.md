# Social autopilot

**First time on a new computer:** install Python, then run `pip install -r requirements.txt` and `python -m playwright install chromium` in this folder.

**Open it:** double-click `start.bat`. The page opens at http://127.0.0.1:5055 and works only on this computer. Keep the black window open while you use it.

**Companies:** pick one at the top of the page, or press Add company. Each has its own folder in `companies` with its settings, week, clips and finished posts. These folders stay on this computer: only the sample is saved to GitHub, so back up the others yourself.

**Each week**
1. Claude writes the week into `companies/<company>/week.json`.
2. The app makes the reels (1080x1920 MP4) and images (1080x1350 JPG) into that company's `output` folder.
3. If a reel needs a Gemini clip: Copy prompt, make the clip in Gemini or Flow, download it, Add clip.
4. Check the posts and press Approve.

Automatic posting is **not connected yet**. For now, upload the files from `output` in Meta Business Suite and TikTok Studio.

## For Claude: writing `week.json`
Read that company's `settings.json` first. Never reuse one company's content or details for another (topic, audience, language). Never invent prices, offers, reviews or facts about the page.
- post: `id` (unique, lowercase and dashes), `type` reel|image, `date`, `time`, `platforms`, `status` "draft", `caption`, `hashtags`, `scenes`
- scene kinds: `hook` (headline), `point` (headline, text, number), `clip` (headline, `prompt` for Gemini, `clip` ""), `cta` (headline)
- `*stars*` highlight words. Headlines: 6 words or fewer. Reels: 10 to 20 seconds in total. Images: one scene.
- Restart the app, or run `python maker.py <company>`, to make new drafts. Don't do both at once.
