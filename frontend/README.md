# CommerceOS dashboard

The React/TypeScript dashboard consumes the FastAPI analytics API through Vite's `/api` development proxy. Start the backend from the repository root, then run `npm.cmd install` and `npm.cmd run dev` from this directory.

The dashboard reads available data coverage before selecting its initial range. Charts and tables use the backend's currency-aware responses; the frontend does not calculate sales or inventory metrics itself.
