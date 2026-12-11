"""Independent synthetic collection oracle. Never imported by classification."""
from email_agent.application.section_planning import request,validate

TEXTS={
 "en":[
 "Course A: Assignment 1 is now assigned. Submit your solution by 12 November.",
 "Course B: Complete and submit problem set 2 by 15 November. This is required coursework.",
 "Course C: Write and submit the laboratory report for task 3 by 19 November.",
 "There is no new assignment. We are discussing last semester's homework in the faculty forum.",
 "The lecture time has changed from Monday to Tuesday. No work needs to be submitted.",
 "Your examination grade is now available in the student portal.",
 "The library will close early for maintenance on Friday.",
 "Course D: Assignment 4 is now assigned. Submit the attached exercises by 21 November."],
 "he":[
 "קורס א: מטלה 1 פורסמה כעת. יש להגיש את הפתרון עד 12 בנובמבר.",
 "קורס ב: יש לפתור ולהגיש את תרגיל 2 עד 15 בנובמבר. זו מטלת חובה.",
 "קורס ג: כתבו והגישו את דוח המעבדה של מטלה 3 עד 19 בנובמבר.",
 "אין מטלה חדשה. בפורום הסגל אנחנו דנים במטלות של הסמסטר הקודם.",
 "מועד ההרצאה הועבר מיום שני ליום שלישי. אין צורך להגיש דבר.",
 "ציון הבחינה שלך זמין כעת בפורטל הסטודנטים.",
 "הספרייה תיסגר מוקדם ביום שישי עקב תחזוקה.",
 "קורס ד: מטלה 4 פורסמה. יש להגיש את התרגילים המצורפים עד 21 בנובמבר."],
 "ar":[
 "مساق أ: تم تعيين المهمة 1 الآن. يجب تسليم الحل بحلول 12 نوفمبر.",
 "مساق ب: يجب حل وتسليم مجموعة التمارين 2 بحلول 15 نوفمبر. هذا تكليف إلزامي.",
 "مساق ج: اكتب وسلم تقرير المختبر للمهمة 3 بحلول 19 نوفمبر.",
 "لا توجد مهمة جديدة. نناقش واجبات الفصل السابق في منتدى المحاضرين.",
 "تغير موعد المحاضرة من الاثنين إلى الثلاثاء. لا يوجد أي عمل مطلوب تسليمه.",
 "علامة امتحانك متاحة الآن في بوابة الطالب.",
 "تغلق المكتبة مبكرا يوم الجمعة لأعمال الصيانة.",
 "مساق د: تم تعيين المهمة 4. سلم التمارين المرفقة بحلول 21 نوفمبر."]}

def case(language,index):
    """Different courses must share a real-task group; discussion is excluded."""
    texts=TEXTS[language]
    if index==0:
        chosen=[texts[i] for i in (0,1,2,3,4,5,6,7)]
        expected={"m0","m1","m2","m7"}
    elif index==1:
        chosen=[texts[i] for i in (0,1,2,3,4,5,6,7)]
        expected={"m0","m1","m2","m7"}
    else:
        chosen=[texts[i] for i in (0,1,3,4,5,6)]
        expected={"m0","m1"} # Reuse must work for one or two messages; only CREATION needs three.
    parent=dict(id="academic",name="Academic correspondence",kind="root",
                purpose="Actual enrolled study, tasks and academic administration; exclude advertising.")
    siblings=[dict(id="required-work",name="Required submissions",kind="section",parent_id="academic",
        purpose="Actual newly assigned work requiring a submission; excludes discussions about tasks, timetable changes and grading.")]
    if index==0:siblings=[]
    mapped={}
    for i,text in enumerate(chosen):
        mapped["m"+str(i)]=dict(account_id="evaluation",message_id="synthetic-"+str(i),subject="Synthetic academic communication",
            sender="fixture@evaluation.invalid",body=text,headers={"thread-id":"fixture-"+str(i)},labels=[],
            internal_date_ms=0,content_complete=True,decision={"category_id":"academic"})
    summaries,data,schema=request(parent,siblings,mapped)
    return dict(language=language,index=index,summaries=summaries,data=data,schema=schema,
                aliases=mapped,siblings=siblings,expected=sorted(expected))

def score(case,raw):
    try:
        groups=validate(raw,case["aliases"],case["siblings"],case["summaries"],case["data"]["parent"]["name"])
        expected=set(case["expected"])
        if not expected:
            correct=not groups
        else:
            correct=len(groups)==1 and set(groups[0]["message_ids"])==expected and (
                groups[0]["target_id"]=="required-work" if case["index"] in (1,2) else groups[0]["target_id"] is None)
        import json
        proposal=json.loads(raw)
        # This broad parent includes administrative mail too: narrowing its
        # title to tasks would misrepresent the existing approved scope.
        correct=correct and proposal["parent_name"] in (None,case["data"]["parent"]["name"])
        return dict(passed=correct,schema=True,groups=len(groups),expected_members=len(expected))
    except (ValueError,TypeError,KeyError):
        return dict(passed=False,schema=False,groups=None,expected_members=len(case["expected"]))


def compatible_saved_response(raw):
    """Project complete old explicit decisions, never fill missing citations."""
    import json
    value=json.loads(raw)
    for group in value.get("groups",[]):
        if "members" in group:continue
        ids=group.get("message_ids",[]);evidence=group.get("evidence",[])
        if len(ids)!=len(evidence) or {e.get("id") for e in evidence}!=set(ids):
            raise ValueError("Old response omitted member evidence")
        group["members"]=group.pop("evidence")
        group.pop("message_ids")
    return json.dumps(value,ensure_ascii=False)
