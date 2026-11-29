import { useEffect, useRef, useState, type FormEvent } from "react"
import {
  getImportStores,
  getInventoryStocktakeHistory,
  getStocktakeCatalog,
  recordInventoryStocktake,
  type ApiCredentials,
  type ImportStore,
  type InventoryStocktake,
  type StocktakeCatalogItem,
} from "./api"

type InventoryStocktakePanelProps = {
  credentials: ApiCredentials
  enabled: boolean
  onStocktakeCommitted: () => void
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value))
}

function countTransition(previous: number | null, counted: number): string {
  return previous === null ? `No prior count → ${counted}` : `${previous} → ${counted}`
}

function stocktakeTransition(item: InventoryStocktake): string {
  return [
    `On hand ${countTransition(item.previous_on_hand, item.counted_on_hand)}`,
    `reserved ${countTransition(item.previous_reserved, item.counted_reserved)}`,
    `incoming ${countTransition(item.previous_incoming, item.counted_incoming)}`,
  ].join(" · ")
}

export function InventoryStocktakePanel({
  credentials,
  enabled,
  onStocktakeCommitted,
}: InventoryStocktakePanelProps) {
  const [stores, setStores] = useState<ImportStore[]>([])
  const [storeId, setStoreId] = useState("")
  const [catalog, setCatalog] = useState<StocktakeCatalogItem[]>([])
  const [catalogStoreId, setCatalogStoreId] = useState("")
  const [productId, setProductId] = useState("")
  const [onHand, setOnHand] = useState("")
  const [reserved, setReserved] = useState("")
  const [incoming, setIncoming] = useState("")
  const [reason, setReason] = useState("")
  const [history, setHistory] = useState<InventoryStocktake[]>([])
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<InventoryStocktake | null>(null)
  const retryRequest = useRef<{ fingerprint: string; requestId: string } | null>(null)
  const selectedProduct = useRef("")
  const catalogLoading = Boolean(storeId && catalogStoreId !== storeId)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    void Promise.all([
      getImportStores(credentials, controller.signal),
      getInventoryStocktakeHistory(credentials, controller.signal),
    ]).then(([nextStores, nextHistory]) => {
      if (controller.signal.aborted) return
      setStores(nextStores)
      setStoreId((current) =>
        nextStores.some((store) => store.id === current) ? current : nextStores[0]?.id ?? "",
      )
      setHistory(nextHistory)
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load stocktake settings.")
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [credentials, enabled])

  useEffect(() => {
    if (!enabled || !storeId) return
    const controller = new AbortController()
    void getStocktakeCatalog(storeId, credentials, controller.signal).then((items) => {
      if (controller.signal.aborted) return
      setCatalog(items)
      setCatalogStoreId(storeId)
      const selected = items.find((item) => item.product_id === selectedProduct.current) ?? items[0]
      selectedProduct.current = selected?.product_id ?? ""
      setProductId(selectedProduct.current)
      setOnHand(selected?.on_hand == null ? "" : String(selected.on_hand))
      setReserved(selected?.reserved == null ? "" : String(selected.reserved))
      setIncoming(selected?.incoming == null ? "" : String(selected.incoming))
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setCatalogStoreId(storeId)
        setError(cause instanceof Error ? cause.message : "Could not load the product catalog.")
      }
    })
    return () => controller.abort()
  }, [credentials, enabled, storeId])

  if (!enabled) return null

  async function refreshStocktakeData(): Promise<void> {
    const [nextCatalog, nextHistory] = await Promise.all([
      getStocktakeCatalog(storeId, credentials),
      getInventoryStocktakeHistory(credentials),
    ])
    setCatalog(nextCatalog)
    setHistory(nextHistory)
    setCatalogStoreId(storeId)
    const selected = nextCatalog.find((item) => item.product_id === selectedProduct.current)
    if (selected) {
      setOnHand(selected.on_hand == null ? "" : String(selected.on_hand))
      setReserved(selected.reserved == null ? "" : String(selected.reserved))
      setIncoming(selected.incoming == null ? "" : String(selected.incoming))
    }
  }

  async function submitStocktake(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting || !storeId || !productId) return
    setError(null)
    setResult(null)

    const countStrings = [onHand, reserved, incoming]
    if (countStrings.some((count) => !/^\d+$/.test(count))) {
      setError("Enter whole-number counts for on hand, reserved, and incoming stock.")
      return
    }
    const counts = countStrings.map(Number)
    if (counts.some((count) => count > 2_147_483_647)) {
      setError("Each stock count must be at most 2,147,483,647.")
      return
    }
    if (reason.trim().length < 5) {
      setError("Enter a reason with at least five characters.")
      return
    }

    const input = {
      store_id: storeId,
      product_id: productId,
      on_hand: counts[0],
      reserved: counts[1],
      incoming: counts[2],
      reason: reason.trim(),
    }
    const fingerprint = JSON.stringify(input)
    const requestId = retryRequest.current?.fingerprint === fingerprint
      ? retryRequest.current.requestId
      : crypto.randomUUID()
    retryRequest.current = { fingerprint, requestId }

    setSubmitting(true)
    let saved: InventoryStocktake
    try {
      saved = await recordInventoryStocktake({ ...input, request_id: requestId }, credentials)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not record this stocktake.")
      setSubmitting(false)
      return
    }
    retryRequest.current = null
    setResult(saved)
    setSubmitting(false)
    onStocktakeCommitted()
    try {
      await refreshStocktakeData()
    } catch {
      setError("Stocktake was recorded, but the recent stocktake list could not be refreshed.")
    }
  }

  return (
    <section className="panel import-panel" aria-labelledby="inventory-stocktake-title">
      <div className="panel-heading import-heading">
        <div>
          <div className="panel-title-row">
            <h2 id="inventory-stocktake-title">Manual stocktake</h2>
            <span className="panel-badge">OWNER / ADMIN</span>
          </div>
          <p>Record a physical count. Each submission appends a new snapshot and keeps the prior count for review.</p>
        </div>
      </div>

      <form className="stocktake-form" onSubmit={(event) => void submitStocktake(event)}>
        <label className="import-field">
          <span>Store</span>
          <select
            value={storeId}
            disabled={loading || submitting || stores.length === 0}
            onChange={(event) => {
              selectedProduct.current = ""
              setStoreId(event.target.value)
              setCatalog([])
              setCatalogStoreId("")
              setProductId("")
              setOnHand("")
              setReserved("")
              setIncoming("")
              setError(null)
              setResult(null)
            }}
          >
            {stores.map((store) => (
              <option key={store.id} value={store.id}>{store.name} · {store.currency}</option>
            ))}
          </select>
        </label>
        <label className="import-field stocktake-product-field">
          <span>Product</span>
          <select
            value={productId}
            disabled={loading || catalogLoading || submitting || catalog.length === 0}
            onChange={(event) => {
              const nextProductId = event.target.value
              selectedProduct.current = nextProductId
              setProductId(nextProductId)
              const selected = catalog.find((item) => item.product_id === nextProductId)
              setOnHand(selected?.on_hand == null ? "" : String(selected.on_hand))
              setReserved(selected?.reserved == null ? "" : String(selected.reserved))
              setIncoming(selected?.incoming == null ? "" : String(selected.incoming))
              setResult(null)
            }}
          >
            {catalog.map((item) => (
              <option key={item.product_id} value={item.product_id}>{item.sku} · {item.product_name}</option>
            ))}
          </select>
        </label>
        <label className="import-field">
          <span>On hand</span>
          <input type="number" min="0" max="2147483647" step="1" required value={onHand} onChange={(event) => setOnHand(event.target.value)} />
        </label>
        <label className="import-field">
          <span>Reserved</span>
          <input type="number" min="0" max="2147483647" step="1" required value={reserved} onChange={(event) => setReserved(event.target.value)} />
        </label>
        <label className="import-field">
          <span>Incoming</span>
          <input type="number" min="0" max="2147483647" step="1" required value={incoming} onChange={(event) => setIncoming(event.target.value)} />
        </label>
        <label className="import-field stocktake-reason-field">
          <span>Reason</span>
          <input
            type="text"
            minLength={5}
            maxLength={500}
            required
            placeholder="For example: monthly cycle count"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        <button className="apply-button import-button" type="submit" disabled={loading || catalogLoading || submitting || !productId}>
          {submitting ? "Recording…" : "Record count"}
        </button>
      </form>

      {stores.length === 0 && !loading && <p className="import-schema-note">Add a store and product before recording a stocktake.</p>}
      {catalog.length === 0 && storeId && !catalogLoading && <p className="import-schema-note">Import a product catalog before recording a stocktake.</p>}
      {catalog.find((item) => item.product_id === productId)?.snapshot_at && (
        <p className="import-schema-note">
          Latest recorded count: {formatDate(catalog.find((item) => item.product_id === productId)!.snapshot_at!)}.
        </p>
      )}
      {error && <div className="error-banner import-message" role="alert">{error}</div>}
      {result && (
        <div className="import-success" role="status">
          {result.sku} saved at {formatDate(result.created_at)}: {stocktakeTransition(result)}.
          {result.already_recorded ? " This request had already been recorded." : ""}
        </div>
      )}

      <div className="import-history">
        <div className="import-history-heading">
          <strong>Recent manual stocktakes</strong>
          <span>{history.length} shown</span>
        </div>
        {history.length === 0 ? (
          <p>No manual stocktakes have been recorded for this organization.</p>
        ) : (
          <ul>
            {history.map((item) => (
              <li key={item.stocktake_id}>
                <span>
                  <strong>{item.store_name} · {item.sku}</strong>
                  <small>{item.reason} · {stocktakeTransition(item)} · {formatDate(item.created_at)}</small>
                </span>
                <span>By {item.user_subject.slice(0, 32)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
