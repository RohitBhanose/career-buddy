"""Apply: pick a job, check the resume made for it, answer its questions, and approve.

The approval button is the only thing that starts an application. Everything the button will send is on
the same page above it.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import streamlit as st

from career_buddy.apply import forms, package
from career_buddy.coach import match
from career_buddy.llm import service_name
from career_buddy.me import resume, wording
from career_buddy.me.pdf import PrintingFailed
from career_buddy.text import safe_url
from dashboard import data, ui

STEP = 10
WORKING = ("starting", "opening", "filling", "sending")
NOW, LATER = "eligible_now", "eligible_later"
STATE_WORDS = {
    "sent": ("Sent", "green"),
    "your_turn": ("Your turn", "orange"),
    "form_found": ("Your turn", "orange"),
    "failed": ("Stopped", "orange"),
    "closed": ("Not sent", "gray"),
    "timed_out": ("Not sent", "gray"),
}


# --- Choosing a job ------------------------------------------------------------------------------


def choose(key: data.Stamp, mine: data.Me) -> None:
    ui.header(
        "Apply",
        "Pick a job. Your resume is fitted to it and you check everything first. Nothing is sent until you approve it.",
    )
    groups = {kind: match.group_openings(data.ranked(key, kind)) for kind in (NOW, LATER)}
    tracked = data.tracked_status(key)
    open_groups = {
        kind: [g for g in found if not any(tracked.get(i.job["job_id"], "saved") != "saved" for i in g)]
        for kind, found in groups.items()
    }
    chosen = st.segmented_control(
        "Which jobs",
        [NOW, LATER],
        default=NOW,
        required=True,
        format_func=lambda kind: f"{ui.ELIGIBILITY_WORDS[kind]} ({len(open_groups[kind])})",
        label_visibility="collapsed",
    )
    found = open_groups[chosen]
    if not found:
        ui.empty("No open posting is left in this list. New ones come with the next daily run.", "apply_list")
        return
    ui.skill_key()
    text = resume.to_markdown(mine.resume)
    with st.container(key="list_apply"):
        for group in found[: ui.limit("apply_list", STEP)]:
            pick_row(key, group[0], text, mine)
    ui.more_button("apply_list", len(found), STEP)


def pick_row(key: data.Stamp, item: match.ScoredJob, text: str, mine: data.Me) -> None:
    """The same row as everywhere else, with the one action this page is about."""
    job = item.job
    can, asked = data.coverage(key, text, job["job_id"], mine.levels)
    with st.container(key=f"jobrow_apply_{job['job_id']}"):
        ui.score_cell(item, "apply", job["job_id"])
        lines = [f"**{ui.common.title_link(job)}**", ui.place_line(job)]
        st.markdown(ui.md("  \n".join(lines)))
        st.markdown(ui.state(job, key.today))
        st.markdown(ui.skill_line(item, data.skill_distances(key)))
        with st.container(horizontal=True, vertical_alignment="center"):
            if st.button("Prepare my application", key=f"prepare_{job['job_id']}", icon=":material/draft:"):
                ui.open_application(job["job_id"])
            if asked:
                st.caption(f"Your resume can show {can} of {asked} skills asked for", width="content")


# --- The resume for this job ---------------------------------------------------------------------


def resume_step(key: data.Stamp, item: match.ScoredJob, mine: data.Me) -> data.Draft | None:
    job_id = item.job["job_id"]
    edited_key = f"edited_{job_id}"
    st.subheader("1. Your resume for this job")
    try:
        made = data.draft(key, job_id, mine, st.session_state.get(edited_key))
    except PrintingFailed as exc:
        st.error(ui.esc(str(exc)))
        return None
    paper, notes = st.columns([1.25, 1], gap="large")
    with paper, st.container(key="paper_job"):
        st.image(made.printed.picture, width="stretch")
    with notes:
        st.markdown("**What this post asks for**")
        items = [(s, "have") for s in (*made.shown, *made.unshown)] + [(s, None) for s in made.missing]
        with st.container(key="skillset_job"):
            st.markdown(ui.skill_items(items) if items else "No skills could be read from this post.")
        if made.missing:
            st.caption("Empty circles are left off your resume, because nothing you gave shows them.")
        st.markdown("**What was changed**\n" + "\n".join(f"- {ui.esc(change)}" for change in made.changes))
        if made.printed.pages > 1:
            st.caption(f"It is {made.printed.pages} pages. For a student, one page is usually better.")
        better_words(key, item, made, edited_key)
        name = package.resume_file_name(mine.details.get("name", ""), item.job["company_name"])
        with st.container(horizontal=True):
            st.download_button(
                "Download the PDF", made.printed.pdf, name, "application/pdf", icon=":material/download:"
            )
            if st.session_state.get(edited_key) and st.button("Undo my edits", icon=":material/undo:"):
                del st.session_state[edited_key]
                st.session_state.pop(f"wording_{job_id}", None)
                st.rerun()
        with st.expander("Edit the text", type="compact"):
            text = st.text_area(
                "Text",
                made.markdown,
                height=380,
                key=f"text_{hash(made.markdown)}",
                label_visibility="collapsed",
            )
            if st.button("Use this text") and text.strip() != made.markdown.strip():
                st.session_state[edited_key] = resume.to_markdown(resume.from_markdown(text))
                st.rerun()
    return made


def better_words(key: data.Stamp, item: match.ScoredJob, made: data.Draft, edited_key: str) -> None:
    """Optional wording help. The press of this button is the permission for this one request."""
    job_id = item.job["job_id"]
    memory = f"wording_{job_id}"
    llm = wording.helper()
    if llm is None:
        return
    name = service_name(llm.provider)
    if st.button(f"Suggest better wording with {name}", icon=":material/edit_note:"):
        with st.spinner("Your lines and the post are being read"):
            st.session_state[memory] = data.better_wording(key, job_id, made.markdown)
        result = st.session_state[memory]
        if not isinstance(result, str) and result.used:
            st.session_state[edited_key] = resume.to_markdown(result.resume)
            st.rerun()
    st.caption(
        f"Sends this post and your summary and bullet lines to {name}, without your name or contact details. "
        "Suggestions that add a number, a skill or a claim are thrown away."
    )
    result = st.session_state.get(memory)
    if isinstance(result, str):
        st.markdown(ui.esc(result))
    elif result:
        refused = (
            f" {result.refused} were thrown away because they claimed more than you did."
            if result.refused
            else ""
        )
        st.markdown(f"{len(result.used)} lines reworded.{refused}")
        if result.used:
            with st.expander("See each change", type="compact"):
                st.markdown(
                    "\n".join(f"- {ui.esc(s.before)}  \n  **{ui.esc(s.after)}**" for s in result.used)
                )


# --- The questions -------------------------------------------------------------------------------


def ask(question: forms.Question, start: str, where: str) -> str:
    """One question as the right kind of box. Returns the answer as text."""
    label = ui.esc(question.label, 300) + ("" if question.required else " (optional)")
    key = f"q_{where}_{question.key}"
    if question.note:
        with st.expander(f"Read: {ui.esc(question.label, 80)}", type="compact"):
            st.text(question.note)
    if question.kind == "choice":
        at = question.options.index(start) if start in question.options else None
        return st.selectbox(label, question.options, index=at, placeholder="Choose", key=key) or ""
    if question.kind == "choices":
        return "; ".join(st.multiselect(label, question.options, placeholder="Choose", key=key))
    if question.kind == "long":
        return st.text_area(label, start, height=110, key=key)
    return st.text_input(label, start, key=key)


def questions_step(item: match.ScoredJob, mine: data.Me, place: forms.Destination) -> tuple[list, dict, bool]:
    """(questions, my answers, whether to keep the new ones)."""
    job = item.job
    st.subheader("2. The questions on the form")
    asked = data.questions(
        job["job_id"], job["url"], job["source"], job["feed_id"] or "", str(job["source_job_id"] or "")
    )
    published = asked is not None
    asked = asked or forms.basic_questions()
    saved = forms.saved_answers()
    boxes = [q for q in asked if q.kind != "file"]
    if published:
        known = {q.key: forms.known_answer(q, mine.details, saved) for q in boxes}
    else:
        known = {q.key: mine.details.get(q.key, "") for q in boxes}
        st.markdown(
            f"{ui.esc(urlsplit(place.url).hostname or 'This site')} does not publish its questions. The helper fills "
            "in what is below, and anything else waits for you in the browser window."
        )
    answers = dict(known)
    open_now = [q for q in boxes if q.required and not known[q.key]]
    if open_now:
        st.markdown(f"**{len(open_now)} for you to answer**")
    left, right = st.columns(2, gap="large")
    for index, question in enumerate(open_now):
        with left if index % 2 == 0 else right:
            answers[question.key] = ask(question, "", job["job_id"])
            if question.only_me:
                st.caption("Only you can answer this. It is not kept.")
    keep = bool(open_now) and st.checkbox("Keep my new answers for other forms", value=True)
    ready = [q for q in boxes if known[q.key]]
    if ready:
        with st.expander(f"{len(ready)} already filled in from your details", type="compact"):
            for question in ready:
                answers[question.key] = ask(question, known[question.key], job["job_id"])
    optional = [q for q in boxes if not q.required and not known[q.key]]
    if optional:
        with st.expander(f"{len(optional)} optional questions", type="compact"):
            for question in optional:
                answers[question.key] = ask(question, "", job["job_id"])
    return asked, answers, keep


# --- Approval ------------------------------------------------------------------------------------


def approval_step(item: match.ScoredJob, made: data.Draft, asked: list, answers: dict, keep: bool) -> None:
    job, place = item.job, forms.destination(item.job)
    company, host = ui.esc(job["company_name"], 60), ui.esc(urlsplit(place.url).hostname or "")
    st.subheader("3. Your approval")
    with st.container(key="card_approve"):
        if place.can_send:
            st.markdown(
                f"This sends the resume and the answers above to **{company}** through {host}. A browser window opens, "
                "fills in the form and presses send. It stops and waits for you if anything unexpected comes up. "
                "An application cannot be taken back."
            )
            if place.system == "lever" and answers.get("city"):
                st.caption("Your location is left out here, because Lever only takes one from its own list.")
            label = "Approve and send"
        elif place.fills_itself:
            st.markdown(
                f"This opens the application form of **{company}** on {host} in a browser window and fills it in with the "
                "answers above. Check it there. **You press send yourself.**"
            )
            label = "Approve and fill in the form"
        else:
            st.markdown(
                f"This opens {host} in a browser window. Go to the application form there; the helper offers to fill "
                f"it in with your details and this resume. **You press send yourself**, because {host} is not a form "
                "this helper may send on its own."
            )
            label = "Approve and open the application"
        if job.get("eligibility") == LATER:
            st.markdown("This post is for people further along than you are, so it may be turned down.")
        left = forms.unanswered(asked, answers)
        busy = package.is_running()
        if left:
            count = (
                "1 question above still needs"
                if len(left) == 1
                else f"{len(left)} questions above still need"
            )
            st.caption(f"{count} your answer.")
        if busy:
            st.caption("Another application is open in the browser. Finish it or close that window first.")
        pressed = st.button(
            label, type="primary", icon=":material/send:", disabled=bool(left or busy), key="approve"
        )  # fmt: skip
    if pressed:
        try:
            data.approve_and_start(job, made, asked, answers, keep)
        except (ValueError, OSError) as exc:
            st.error(ui.esc(str(exc)))
            return
        st.rerun()


def by_hand(item: match.ScoredJob, made: data.Draft) -> None:
    st.subheader("2. Apply on their site")
    with st.container(key="card_approve"):
        host = ui.esc(urlsplit(item.job["url"] or "").hostname or "")
        if host:
            st.markdown(f"{host} does not allow helpers, so download the PDF above and apply there yourself.")
        else:
            st.markdown("This job has no link. Download the PDF above and apply the way the post says.")
        with st.container(horizontal=True):
            if link := safe_url(item.job["url"]):
                st.link_button("Open the post", link, icon=":material/open_in_new:")
            if st.button("I sent it", icon=":material/check:"):
                data.mark_applied(item.job)
                st.rerun()


# --- While the browser is open -------------------------------------------------------------------


@st.fragment(run_every=2)
def live_status(job: dict) -> None:
    """Follows the helper. When it ends, the whole page is drawn again."""
    status = package.status(job["job_id"])
    if not status or status["state"] in package.FINAL:
        st.rerun()
    with st.container(key="card_status"):
        word, colour = STATE_WORDS.get(status["state"], ("Working", "green"))
        st.markdown(f"{ui.badge(word, colour)} {ui.esc(status['message'])}")
        if status["state"] == "form_found":
            host = ui.esc(urlsplit(status["url"]).hostname or "")
            st.markdown(f"The form is on **{host}**.")
            if st.button(f"Fill in the form on {host}", type="primary", icon=":material/edit:"):
                package.command(job["job_id"], "fill", status["url"])
        lists = (
            ("Waiting for you", "left"),
            ("No place found for", "unplaced"),
            ("Not on the page you approved", "unseen"),
        )
        for title, name in lists:
            if status.get(name):
                st.markdown(f"**{title}**\n" + "\n".join(f"- {ui.esc(label, 140)}" for label in status[name]))
        if status.get("filled"):
            st.caption(f"Filled in: {ui.esc(', '.join(status['filled']), 400)}")
        if status["state"] not in WORKING:
            st.button("Stop", on_click=package.command, args=(job["job_id"], "stop"), icon=":material/close:")


def finished(job: dict, status: dict) -> bool:
    """What happened to a run that is over. True when there is nothing left to do."""
    word, colour = STATE_WORDS[status["state"]]
    with st.container(key="card_status"):
        st.markdown(f"{ui.badge(word, colour)} {ui.esc(status['message'])}")
        if status["state"] == "sent":
            if status.get("confirmation"):
                host = ui.esc(urlsplit(status.get("page") or "").hostname or "The site")
                st.caption(f"{host} said: “{ui.esc(status['confirmation'], 160)}”")
            st.page_link("views/applications.py", label="See it under Applications", icon=":material/list:")
            return True
        st.markdown(
            "If you did send it in that window, say so and it is recorded. Otherwise approve it again below."
        )
        if st.button("I sent it", icon=":material/check:"):
            data.mark_applied(job)
            st.rerun()
    return False


# --- The page ------------------------------------------------------------------------------------


def prepare(key: data.Stamp, item: match.ScoredJob, mine: data.Me) -> None:
    job = item.job
    if st.button("All jobs", icon=":material/arrow_back:", type="tertiary"):
        st.query_params.clear()
        st.rerun()
    ui.header(ui.esc(job["title"], 120), ui.md(ui.common.company_and_place(job) + ui.credit(job)))
    with st.container(horizontal=True, vertical_alignment="center", key="facts"):
        st.markdown(ui.state(job, key.today).replace("  \n", ". ").replace("]. ", "] "), width="content")
        if link := safe_url(job["url"]):
            st.link_button("Read the post", link, type="tertiary", icon=":material/open_in_new:")
    status = package.status(job["job_id"])
    if status and status["state"] not in package.FINAL:
        live_status(job)
        return
    if status and finished(job, status):
        return
    if job.get("eligibility") != NOW and job.get("reasons"):
        # The first reason is always the one that decided it.
        st.markdown(f"**Think twice before you apply.** {ui.esc(job['reasons'][0], 300).rstrip('.')}.")
    made = resume_step(key, item, mine)
    if made is None:
        return
    place = forms.destination(job)
    if place.system == "by_hand":
        by_hand(item, made)
        return
    asked, answers, keep = questions_step(item, mine, place)
    approval_step(item, made, asked, answers, keep)


def render() -> None:
    key = data.stamp()
    if key.public:
        ui.private_page("Apply", "This page")
        return
    mine = data.me()
    if not mine.resume:
        ui.header("Apply", "Your resume, fitted to each job, sent only after you approve it.")
        ui.empty("Add your resume first. Everything on this page is made from it.", "apply")
        st.page_link("views/me.py", label="Add my resume", icon=":material/upload_file:")
        return
    job_id = st.query_params.get("job") or package.is_running()
    item = data.job(key, job_id) if job_id else None
    if job_id and item is None:
        st.warning("That posting is no longer open.")
    if item:
        prepare(key, item, mine)
    else:
        choose(key, mine)


render()
