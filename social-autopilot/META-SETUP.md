# Connect Facebook and Instagram

You do this once, for all companies. Meta sometimes changes its menu names.
Never send the key, your password or a login code to anyone, including in a chat.

## Before you start
- The Facebook Page is in your business portfolio at business.facebook.com. For a client, ask them to give your portfolio access to their Page and Instagram. Never take their password.
- The Instagram account is a professional account and is linked to that Facebook Page.

## 1. Make a Meta app
1. Open developers.facebook.com, log in, and choose **My Apps**, then **Create app**.
2. Name it, for example "My Poster". Avoid the words Facebook, Instagram and Meta in the name.
3. Choose the use case for managing your **Page**, and add the one for managing content on **Instagram** if you can.
4. Connect it to your business portfolio.
5. When Meta asks, publish the app (switch it to **Live**). Until then, only people with a role on the app can see its posts. Meta may ask for a privacy policy web address.

## 2. Make the key
1. Open business.facebook.com, then **Settings**, **Users**, **System users**.
2. Add a system user, for example "Poster".
3. Choose **Assign assets**. Give it your app, the Facebook Page and the Instagram account. For the Page and Instagram, allow content.
4. Choose **Generate token**, pick your app, and tick:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`, `business_management`
   If Instagram posting is refused later, make a new key that also has `ads_read` and `ads_management`. Those also give access to ads, so leave them out unless they are needed.
5. Copy the key. Meta shows it only once. If you choose a 60-day key, put a reminder in your calendar to replace it.

## 3. Put it in the app
1. Open `start.bat`, choose the company, and open **Automatic posting**.
2. Paste the key and press **Save key**.
3. Choose that company's Facebook Page. Check that the Instagram name beside it is right.
4. Press **Turn on posting**.

## 4. Try one post first
Approve one image post for a few minutes from now. Check it on Facebook and Instagram, using a phone that is not logged in to your account if you can. Approve the rest only after that.

## If something goes wrong
- **Not posted:** the reason is shown. Fix it, then press Try again.
- **Not sure if it was posted:** look at the page first. If it is there, press It is online.
- **Missed its time:** the app was closed for more than 6 hours after the posting time. Choose a new time and approve it again.
- **To stop everything:** close the app, or press Turn off posting for each company. To cancel the key itself, remove it from the system user at Meta.
