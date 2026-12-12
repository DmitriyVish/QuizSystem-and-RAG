//  форма создания черновика.
const form = document.querySelector("#draft-form");
const tokenInput = document.querySelector("#admin-token");
const fileInput = document.querySelector("#quiz-file");
const submitButton = document.querySelector("#create-draft");
const result = document.querySelector("#draft-result");

/**
 * Показывает состояние запроса рядом с формой.
 * @param {string} message Текст для администратора.
 * @param {"pending" | "success" | "error"} kind Состояние операции.
 * @returns {void}
 */
function showResult(message, kind) {
    result.dataset.kind = kind;
    result.textContent = message;
}

/**
 * Преобразует ответ FastAPI в текст для формы.
 * @param {number} status HTTP-статус ответа.
 * @param {unknown} detail Поле detail из JSON-ответа.
 * @returns {string} Сообщение для администратора.
 */
function describeApiError(status, detail) {
    if (typeof detail === "string" && detail) {
        return detail;
    }

    if (Array.isArray(detail) && detail.length > 0) {
        return detail.map(({ loc, msg }) => {
            const field = Array.isArray(loc) ? loc.slice(1).join(" → ") : "";
            return field ? `${field}: ${msg}` : msg;
        }).join("\n");
    }

    return `Сервер не смог создать черновик (HTTP ${status}).`;
}

/**
 * Читает JSON и отправляет его в API создания черновика.
 * @param {SubmitEvent} event Событие отправки формы.
 * @returns {Promise<void>} Завершается после обновления сообщения в форме.
 */
async function createDraft(event) {
    event.preventDefault();
    if (submitButton.disabled) {
        return;
    }

    const token = tokenInput.value.trim();
    const file = fileInput.files?.[0];
    if (!token || !file) {
        showResult("Введи токен администратора и выбери JSON-файл.", "error");
        return;
    }

    submitButton.disabled = true;
    showResult("Создаём черновик…", "pending");

    try {
        const rawJson = await file.text();
        JSON.parse(rawJson); // Проверяем синтаксис до отправки файла в API.

        const response = await fetch("/admin/sessions", {
            method: "POST",
            headers: {
                "Authorization": `Bearer ${token}`,
                "Content-Type": "application/json",
            },
            body: rawJson,
        });

        const data = await response.json().catch(() => null);
        if (!response.ok) {
            showResult(describeApiError(response.status, data?.detail), "error");
            return;
        }

        if (typeof data?.session_id !== "string" || !data.session_id) {
            showResult("Сервер вернул ответ без ID сессии.", "error");
            return;
        }

        showResult(`Черновик создан. ID сессии: ${data.session_id}`, "success");
    } catch (error) {
        const message = error instanceof SyntaxError
            ? "Файл содержит некорректный JSON."
            : "Не удалось прочитать файл или связаться с сервером.";
        showResult(message, "error");
    } finally {
        submitButton.disabled = false;
    }
}

form.addEventListener("submit", createDraft);
submitButton.disabled = false;