-- v106: ควบกะ (จ่าย 2 วัน) as an owner's decision on the timetable (owner, 29 Nov 2026, SB-FR008 14/11/2026: "this one is a ควบกะ ...
-- twice the pay"): a day whose scans do not show the two shifts. app/attendance.py DECISIONS / FRACTION (2.0); app/payroll.py
-- count_attendance counts it 2, never doubled again. Safe to run again.
alter table attendance_reviews drop constraint if exists attendance_reviews_decision_check;
alter table attendance_reviews add constraint attendance_reviews_decision_check
    check (decision = any (array['approve', 'half', 'full_penalty', 'unpaid', 'double']));
