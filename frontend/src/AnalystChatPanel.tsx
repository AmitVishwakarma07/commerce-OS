import { useEffect, useState, type FormEvent } from "react"
import {
  askAnalyst,
  deleteAgentConversation,
  getAgentConversation,
  getAgentConversations,
  type AgentConversationDetail,
  type AgentConversationSummary,
  type AnalystAnswer,
  type ApiCredentials,
} from "./api"

type AnalystChatPanelProps = {
  credentials: ApiCredentials
  startDate: string
  endDate: string
  onAnswer: (answer: AnalystAnswer) => void
}

function conversationDate(value: string): string {
  const hasTimezone = value.endsWith("Z") || /[+-]\d{2}:\d{2}$/.test(value)
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" })
    .format(new Date(hasTimezone ? value : `${value}Z`))
}

export function AnalystChatPanel({ credentials, startDate, endDate, onAnswer }: AnalystChatPanelProps) {
  const [conversations, setConversations] = useState<AgentConversationSummary[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [thread, setThread] = useState<AgentConversationDetail | null>(null)
  const [draft, setDraft] = useState("")
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loadedListOrganization, setLoadedListOrganization] = useState<string | null>(null)
  const [loadedThreadId, setLoadedThreadId] = useState<string | null>(null)
  const organizationKey = credentials.organizationId ?? "none"
  const listLoading = loadedListOrganization !== organizationKey
  const threadLoading = activeId !== null && loadedThreadId !== activeId

  useEffect(() => {
    const controller = new AbortController()
    void getAgentConversations(credentials, controller.signal).then((result) => {
      if (controller.signal.aborted) return
      setConversations(result.items)
      setLoadedListOrganization(organizationKey)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load saved conversations.")
        setLoadedListOrganization(organizationKey)
      }
    })
    return () => controller.abort()
  }, [credentials, organizationKey])

  useEffect(() => {
    if (!activeId) return
    const controller = new AbortController()
    void getAgentConversation(activeId, credentials, controller.signal).then((result) => {
      if (!controller.signal.aborted) {
        setThread(result)
        setLoadedThreadId(activeId)
      }
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load this conversation.")
        setLoadedThreadId(activeId)
      }
    })
    return () => controller.abort()
  }, [activeId, credentials])

  function startNewConversation() {
    setActiveId(null)
    setThread(null)
    setLoadedThreadId(null)
    setDraft("")
    setError(null)
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || asking) return
    setAsking(true)
    setError(null)
    try {
      const answer = await askAnalyst(question, credentials, activeId)
      onAnswer(answer)
      setDraft("")
      setActiveId(answer.conversation_id)
      const now = new Date().toISOString()
      const currentThread = thread?.id === answer.conversation_id
        ? thread
        : {
            id: answer.conversation_id,
            title: question.slice(0, 157),
            created_at: now,
            updated_at: now,
            messages: [],
          }
      const firstPosition = currentThread.messages.at(-1)?.position ?? -1
      setThread({
        ...currentThread,
        updated_at: now,
        messages: [
          ...currentThread.messages,
          {
            id: `pending-${answer.agent_run_id}-user`,
            position: firstPosition + 1,
            role: "user",
            content: question,
            agent_run_id: answer.agent_run_id,
            created_at: now,
          },
          {
            id: `pending-${answer.agent_run_id}-assistant`,
            position: firstPosition + 2,
            role: "assistant",
            content: answer.answer,
            agent_run_id: answer.agent_run_id,
            created_at: now,
          },
        ],
      })
      setLoadedThreadId(answer.conversation_id)
      try {
        const [detail, saved] = await Promise.all([
          getAgentConversation(answer.conversation_id, credentials),
          getAgentConversations(credentials),
        ])
        setThread(detail)
        setConversations(saved.items)
        setLoadedListOrganization(organizationKey)
      } catch {
        setError("Your answer was saved, but the conversation list could not be refreshed.")
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Commerce Analyst could not answer.")
    } finally {
      setAsking(false)
    }
  }

  async function removeConversation(conversation: AgentConversationSummary) {
    if (!window.confirm(`Delete “${conversation.title}” and its saved messages?`)) return
    setError(null)
    try {
      await deleteAgentConversation(conversation.id, credentials)
      setConversations((items) => items.filter((item) => item.id !== conversation.id))
      if (activeId === conversation.id) startNewConversation()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Conversation could not be deleted.")
    }
  }

  return (
    <section className="panel analyst-panel" id="assistant" aria-labelledby="analyst-title">
      <div className="panel-heading analyst-heading">
        <div>
          <div className="panel-title-row"><h2 id="analyst-title">Commerce Analyst</h2><span className="panel-badge">READ ONLY</span></div>
          <p>Ask a question about your organization's sales and inventory.</p>
        </div>
        <span className="analyst-mark" aria-hidden="true">✦</span>
      </div>

      <div className="analyst-chat-layout">
        <aside className="analyst-conversation-sidebar" aria-label="Saved conversations">
          <button className="apply-button analyst-new-button" type="button" disabled={asking} onClick={startNewConversation}>
            New conversation
          </button>
          <div className="analyst-conversation-list">
            {conversations.map((conversation) => (
              <div className={`analyst-conversation-item ${activeId === conversation.id ? "conversation-active" : ""}`} key={conversation.id}>
                <button type="button" className="analyst-conversation-select" onClick={() => {
                  if (activeId === conversation.id) return
                  setError(null)
                  setThread(null)
                  setLoadedThreadId(null)
                  setActiveId(conversation.id)
                }}>
                  <strong>{conversation.title}</strong>
                  <small>{conversationDate(conversation.updated_at)}</small>
                </button>
                <button
                  type="button"
                  className="analyst-conversation-delete"
                  aria-label={`Delete ${conversation.title}`}
                  title="Delete saved conversation"
                  onClick={() => void removeConversation(conversation)}
                  disabled={asking}
                >×</button>
              </div>
            ))}
            {!listLoading && conversations.length === 0 && <p className="analyst-conversation-empty">No saved conversations yet.</p>}
            {listLoading && <p className="analyst-conversation-empty">Loading conversations…</p>}
          </div>
        </aside>

        <div className="analyst-chat-main">
          {threadLoading && <div className="analyst-loading" role="status">Loading this conversation…</div>}
          <div className="analyst-message-list" aria-live="polite">
            {thread?.messages.map((message) => (
              <article className={`analyst-message message-${message.role}`} key={message.id}>
                <span>{message.role === "user" ? "You" : "Commerce Analyst"}</span>
                <p>{message.content}</p>
                {message.agent_run_id && <small title={`Audit run ${message.agent_run_id}`}>Run {message.agent_run_id.slice(0, 8)}</small>}
              </article>
            ))}
            {!thread && !activeId && !asking && <p className="analyst-chat-empty">Start with a question or choose a saved conversation.</p>}
          </div>

          <div className="analyst-examples" aria-label="Example questions">
            <button type="button" disabled={asking || threadLoading || !startDate || !endDate} onClick={() => setDraft(`Summarize sales from ${startDate} to ${endDate}`)}>Selected period summary</button>
            <button type="button" disabled={asking || threadLoading || !startDate || !endDate} onClick={() => setDraft(`Which products drove the most sales from ${startDate} to ${endDate}?`)}>Top products in this period</button>
            <button type="button" disabled={asking || threadLoading} onClick={() => setDraft("Which products need inventory attention?")}>Inventory attention</button>
          </div>
          <form className="analyst-form" onSubmit={(event) => void submitQuestion(event)}>
            <label htmlFor="analyst-question">Your question</label>
            <textarea
              id="analyst-question"
              disabled={asking || threadLoading}
              maxLength={2000}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={startDate && endDate ? `Ask about sales from ${startDate} to ${endDate}, products, or inventory health.` : "Ask about sales, products, or inventory health."}
              rows={3}
              value={draft}
            />
            <div className="analyst-form-footer">
              <span>Saved conversations are private to your user in this workspace. Follow-ups send up to 12 recent messages to the configured model; avoid sensitive details. Deleting a conversation removes its text, while run metadata remains in the owner audit.</span>
              <button className="apply-button" type="submit" disabled={asking || threadLoading || !draft.trim()}>
                {asking ? "Analyzing…" : "Ask analyst"}
              </button>
            </div>
          </form>
          {asking && <div className="analyst-loading" role="status">Checking current analytics…</div>}
          {error && <div className="error-banner analyst-error" role="alert">{error}</div>}
        </div>
      </div>
    </section>
  )
}
