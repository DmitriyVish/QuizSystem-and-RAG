from datetime import UTC 
from io import BytesIO 
from pathlib import Path 
from threading import Lock
from xml.sax.saxutils import escape 

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate

from app.schemas import SessionReport

_FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
_FONT_NAME = "QuizSystemDejaVuSans"
_PDF_LOCK = Lock()

_ANSWER_STATUS = {
    True: "Верно",
    False: "Неверно",
    None: "Без ответа"
}

def render_session_report_pdf(report: SessionReport) -> bytes:
    """Формирует PDF со сводкой и разбором ответов участников.

    Args:
        report: Готовые данные сессии из QuizStorage.get_session_report().

    Returns:
        Байты PDF-документа в формате A4.

    Raises:
        FileNotFoundError: В системе отсутствует файл шрифта DejaVu Sans.
        reportlab.pdfbase.ttfonts.TTFError: Не удалось прочитать шрифт.
        reportlab.platypus.doctemplate.LayoutError: ReportLab не смог
            разместить содержимое на страницах.
    """
    with _PDF_LOCK:
        if _FONT_NAME not in pdfmetrics.getRegisteredFontNames():
            raise FileNotFoundError(f"Файл шрифта не найден: {_FONT_PATH}")
        pdfmetrics.registerFont(TTFont(_FONT_NAME, str(_FONT_PATH)))
        
    body = ParagraphStyle(
        "ReportBody",
        fontName=_FONT_NAME,
        fontSize=10,
        leading=15,
            paceAfter=5,
        textColor=colors.HexColor("#243247")
    )
        
    heading = ParagraphStyle(
        "ReportHeading",
        parent=body,
        fontSize=14,
        leading=20,
        spaceBefore=12,
        spaceAfter=8,
        keepWithNext=True
    )
        
    title = ParagraphStyle(
        "ReportTitle",
        parent=heading,
        fontSize=21,
        leading=28,
        spaceBefore=0
    )
        
    question = ParagraphStyle(
        "ReportQuestion",
        parent=body,
        spaceBefore=6,
        keepWithNext=True
    )
    
    published_at = report.published_at.astimezone(UTC)
    generated_at = report.generated_at.astimezone(UTC)
    
    story: list[Flowable] = [
        Paragraph("Отчёт по сессии", title),
        Paragraph(escape(report.title), heading),
        Paragraph(f"Опубликовано: {published_at:%d.%m.%Y %H:%M:%S} UTC", body),
        Paragraph(f"Отчёт сформирован: {generated_at:%d.%m.%Y %H:%M:%S} UTC", body),
        Paragraph(
            f"Вопросов: {report.total_questions} · "
            f"Участников: {report.total_participants} · "
            f"Завершили викторину: {report.completed_participants}",
            body,
        ),
        Paragraph("Результаты участников", heading)
    ]
    
    if not report.participants:
        story.append(Paragraph("Участники не зарегистрированы.", body))

    for participant in report.participants:
        status = "Завершил" if participant.is_completed else "Не завершил"
        story.append(
            Paragraph(
                f"№ {participant.report_number}. {escape(participant.name)} · "
                f"Место: {participant.place} · "
                f"Ответов: {participant.answered_questions}/{report.total_questions} · "
                f"Верных: {participant.correct_answers} · {status}",
                body
            )
        )

    if report.participants:
        story.append(Paragraph("Разбор ответов", heading))

    for participant in report.participants:
        story.append(
            Paragraph(
                f"№ {participant.report_number}. {escape(participant.name)}",
                heading,
            )
        )
        
        for answer in participant.answers:
            # Экранируем текст из викторины, чтобы Paragraph вывел его буквально.
            selected = (
                "Без ответа"
                if answer.selected_answer is None
                else escape(answer.selected_answer)
            )
            story.extend(
                [
                    Paragraph(
                        f"{answer.question_number}. {escape(answer.question_text)}",
                        question,
                    ),
                    Paragraph(
                        f"Ответ участника: {selected}<br/>"
                        f"Правильный ответ: {escape(answer.correct_answer)}<br/>"
                        f"Результат: {_ANSWER_STATUS[answer.is_correct]}",
                        body
                    ),
                ]
            )

    with BytesIO() as output:
        document = SimpleDocTemplate(
            output,
            pagesize=A4,
            title="Отчёт по сессии QuizSystem",
        )
        # При параллельных запросах шрифт используется одной сборкой за раз.
        with _PDF_LOCK:
            document.build(story)
        return output.getvalue()    
        