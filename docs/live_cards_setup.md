# การ์ดสดระหว่างเกม (ประตู · พักครึ่ง · จบเกม) บนคลาวด์

ตั้งครั้งเดียว ประมาณ 15 นาที หลังจากนั้นปิดคอมได้

## ระบบทำอะไร
- GitHub Actions เช็กทุก 15 นาทีว่ามีแมตช์ของทีมใหญ่ 5 ทีม (ลิเวอร์พูล แมนยู อาร์เซนอล เชลซี แมนซิตี้) กำลังจะเตะหรือเตะอยู่ไหม
  - นับเฉพาะพรีเมียร์ลีกและยูฟ่าแชมเปียนส์ลีก
- ถ้ามี ระบบจะเฝ้าทุก 1 นาทีจนจบเกม แล้วลงการ์ดเองเข้า FB และ IG
  - **ประตู:** ลงทุกครั้งที่สกอร์เปลี่ยน
  - **พักครึ่ง:** ลงครั้งเดียวตอนพักครึ่ง
  - **จบเกม:** รอรูปจากรายงานผลแมตช์ได้นานสุด 40 นาที
- **ลงเฉพาะเมื่อ ESPN กับ football-data.org บอกสกอร์ตรงกัน** ถ้ายังไม่ตรงก็รอต่อ
- รูปมาจาก ESPN (ส่วนใหญ่เป็นของ Getty) และใส่ชื่อช่างภาพทุกครั้ง
  - ถ้าไม่เจอรูปที่คำบรรยายมีชื่อคนยิง การ์ดจะใช้โลโก้ทีมตัวใหญ่แทน
- ประวัติการโพสต์อยู่ที่ `social_posts/live/state.json` ใน repo

## ตั้งค่า (ผู้ใช้ทำเอง)
1. **ขอคีย์ football-data.org (ฟรี):** สมัครที่ https://www.football-data.org/client/register แล้วรอคีย์ทางอีเมล
2. **สร้าง repo บน GitHub แบบ Public:** ตั้งชื่ออะไรก็ได้ เช่น `football-live-cards` และไม่ต้องติ๊กสร้าง README
   - ที่ต้องเป็น Public เพราะ (1) Actions ใช้ฟรีไม่จำกัดนาที (2) IG ต้องดึงรูปการ์ดจากลิงก์สาธารณะ
   - ค่าลับจะไม่อยู่ใน repo แต่เก็บใน Secrets ที่เข้ารหัสไว้
3. **ส่งโค้ดขึ้น repo:** รันใน PowerShell ทีละบรรทัด และเปลี่ยน `<URL ของ repo>` เป็นของคุณ
   ```powershell
   cd F:\YOUTUBE\cloud_live
   git remote add origin <URL ของ repo>.git
   git push -u origin main
   ```
   ถ้ามีหน้าล็อกอิน GitHub เด้งขึ้นมา ให้ล็อกอินเอง
4. **ใส่ Secrets:** ไปที่ repo → Settings → Secrets and variables → Actions → New repository secret แล้วเพิ่มทีละตัว
   - `FB_PAGE_ID` และ `FB_PAGE_TOKEN`: คัดลอกค่าจากไฟล์ `F:\YOUTUBE\.env`
   - `IG_USER_ID`: คัดลอกจาก `.env` เหมือนกัน
   - `FOOTBALL_DATA_KEY`: คีย์จากข้อ 1
5. **ทดสอบ:** ไปที่แท็บ Actions → live-cards → Run workflow
   - ถ้าตอนนั้นไม่มีแมตช์ จะขึ้น `active=false` และจบเลย ถือว่าปกติ

## แก้ไขภายหลัง
- แก้โค้ดใน `F:\YOUTUBE\pipeline\` แล้วส่งขึ้น repo ใหม่:
  ```powershell
  cd F:\YOUTUBE
  .venv\Scripts\python.exe tools/make_live_bundle.py
  cd cloud_live
  git pull
  git add -A
  git commit -m update
  git push
  ```
- **เพิ่มชื่อนักเตะภาษาไทย:** แก้ `library/players_th.json` ถ้านักเตะไม่มีในไฟล์ การ์ดจะใช้ชื่อภาษาอังกฤษ
- **ทดสอบหน้าตาจากแมตช์ที่จบแล้ว (ไม่โพสต์จริง):**
  ```powershell
  .venv\Scripts\python.exe pipeline/live_cards.py replay <slug> <YYYYMMDD> <event id>
  ```
- **ถ้า token FB หมดอายุ:** อัปเดต secret `FB_PAGE_TOKEN` ใน GitHub ด้วย ไม่อย่างนั้นการโพสต์จะล้ม ดูข้อผิดพลาดได้ในแท็บ Actions
