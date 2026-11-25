
export class ServiceError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    public readonly status = 503,
    public readonly retryable = false,
  ) {
    super(message);
    this.name = "ServiceError";
  }
}
const TRANSIENT_CONNECTION_CODES = new Set(["P1001", "P1002", "P1008", "P1017", "P2024"]);
export function isTransientInfraError(error: unknown): boolean {
  if (error instanceof ServiceError || !(error instanceof Error)) return false;
  const code = (error as { code?: unknown }).code;
  return (typeof code === "string" && TRANSIENT_CONNECTION_CODES.has(code)) || error.name === "PrismaClientInitializationError";
}
