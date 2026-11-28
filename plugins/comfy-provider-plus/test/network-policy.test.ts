import { describe, expect, it, vi } from "vitest";
import { ComfyClient } from "../src/comfy/client.js";
import {
  assertUrlAllowedByPrivateNetworkPolicy,
  isPrivateOrLoopbackHostname,
} from "../src/comfy/network-policy.js";

describe("network-policy", () => {
  it("识别私网/回环主机名", () => {
    expect(isPrivateOrLoopbackHostname("127.0.0.1")).toBe(true);
    expect(isPrivateOrLoopbackHostname("10.10.12.140")).toBe(true);
    expect(isPrivateOrLoopbackHostname("192.168.1.1")).toBe(true);
    expect(isPrivateOrLoopbackHostname("172.16.0.1")).toBe(true);
    expect(isPrivateOrLoopbackHostname("localhost")).toBe(true);
    expect(isPrivateOrLoopbackHostname("::1")).toBe(true);
    expect(isPrivateOrLoopbackHostname("example.com")).toBe(false);
    expect(isPrivateOrLoopbackHostname("8.8.8.8")).toBe(false);
  });

  it("allowPrivateNetwork=false 时拒绝私网 URL", () => {
    expect(() =>
      assertUrlAllowedByPrivateNetworkPolicy("http://127.0.0.1:8188", false),
    ).toThrow(/私网\/回环目标被策略拒绝/);
    expect(() =>
      assertUrlAllowedByPrivateNetworkPolicy("https://example.com/ok", false),
    ).not.toThrow();
  });

  it("redirect 到私网被拒（策略对 Location 强制执行）", async () => {
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("example.com")) {
        return new Response(null, {
          status: 302,
          headers: { Location: "http://127.0.0.1:9/secret" },
        });
      }
      // 若策略未拦截，不应真正打到私网
      return new Response("should-not-reach", { status: 200 });
    });

    const client = new ComfyClient({
      baseUrl: "http://example.com",
      timeoutMs: 5_000,
      pollIntervalMs: 100,
      maxUploadBytes: 1024,
      allowPrivateNetwork: false,
      fetchImpl: fetchImpl as unknown as typeof fetch,
    });

    await expect(client.submitPrompt({ "1": { class_type: "X", inputs: {} } })).rejects.toMatchObject(
      {
        code: "VALIDATION_FAILED",
        message: expect.stringMatching(/私网\/回环目标被策略拒绝/),
      },
    );
    // 首跳发出后，第二跳（私网）不得发出
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(String(fetchImpl.mock.calls[0]?.[0])).toContain("example.com");
  });

  it("超大响应被拒（Content-Length）", async () => {
    const fetchImpl = vi.fn(async () => {
      return new Response(null, {
        status: 200,
        headers: {
          "content-type": "image/png",
          "content-length": String(10 * 1024 * 1024),
        },
      });
    });

    const client = new ComfyClient({
      baseUrl: "http://example.com",
      timeoutMs: 5_000,
      pollIntervalMs: 100,
      maxUploadBytes: 1024,
      maxResponseBytes: 2048,
      allowPrivateNetwork: false,
      fetchImpl: fetchImpl as unknown as typeof fetch,
    });

    await expect(
      client.downloadOutput({ filename: "out.png", type: "output" }),
    ).rejects.toMatchObject({
      code: "EXECUTION_FAILED",
      message: expect.stringMatching(/超过上限/),
    });
  });

  it("超大响应被拒（流式累计字节）", async () => {
    const big = Buffer.alloc(4096, 1);
    const fetchImpl = vi.fn(async () => {
      return new Response(big, {
        status: 200,
        headers: { "content-type": "application/octet-stream" },
      });
    });

    const client = new ComfyClient({
      baseUrl: "http://example.com",
      timeoutMs: 5_000,
      pollIntervalMs: 100,
      maxUploadBytes: 1024,
      maxResponseBytes: 1024,
      allowPrivateNetwork: false,
      fetchImpl: fetchImpl as unknown as typeof fetch,
    });

    await expect(
      client.downloadOutput({ filename: "out.bin", type: "output" }),
    ).rejects.toMatchObject({
      code: "EXECUTION_FAILED",
      message: expect.stringMatching(/超过上限/),
    });
  });

  it("allowPrivateNetwork=false 时构造期拒绝私网 baseUrl", () => {
    expect(
      () =>
        new ComfyClient({
          baseUrl: "http://10.10.12.140:8188",
          timeoutMs: 1000,
          pollIntervalMs: 100,
          maxUploadBytes: 1024,
          allowPrivateNetwork: false,
        }),
    ).toThrow(/私网\/回环目标被策略拒绝/);
  });
});
