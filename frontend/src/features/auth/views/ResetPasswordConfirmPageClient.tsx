"use client";

import {CloudLoader} from "@/components/shared-commerce/CloudLoader";
import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { LockKeyhole } from "lucide-react";
import styles from "../components/AuthLayout.module.css";
import {AuthPasswordStrength} from "../components/AuthFormControls";
import { authApi } from "@/lib/api/endpoints";
import {
  getApiFieldError,
  parseApiValidationError,
  type ApiFieldErrors,
} from "@/lib/api/validation";
import { ApiFormError } from "@/components/feedback/ApiFormError";
import {
  AuthButton,
  AuthLayout,
  AuthPasswordInput,
} from "../components/AuthLayout";

function getParamValue(value: string | string[] | undefined) {
  if (Array.isArray(value)) return value[0] ?? "";
  return value ?? "";
}

function safeDecode(value: string) {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export function ResetPasswordConfirmPageClient() {
  const params = useParams();
  const router = useRouter();

  const uid = safeDecode(getParamValue(params.uid));
  const token = safeDecode(getParamValue(params.token));

  const [values, setValues] = useState({
    password: "",
    confirmPassword: "",
  });
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState<ApiFieldErrors>({});
  const [success, setSuccess] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  function updateField(name: keyof typeof values, value: string) {
    setValues((current) => ({ ...current, [name]: value }));

    if (fieldErrors[name]) {
      setFieldErrors((current) => {
        const next = { ...current };
        delete next[name];
        return next;
      });
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setFieldErrors({});

    if (!uid || !token) {
      setError("Invalid reset link. Please request a new password reset email.");
      return;
    }

    if (values.password !== values.confirmPassword) {
      setFieldErrors({
        confirmPassword: ["Passwords do not match."],
      });
      setError("Please correct the highlighted fields.");
      return;
    }

    setIsSubmitting(true);

    try {
      await authApi.confirmPasswordReset(uid, token, values.password);
      setSuccess(true);

      setTimeout(() => {
        router.replace("/login");
      }, 1500);
    } catch (err) {
      const parsed = parseApiValidationError(
        err,
        "Unable to reset password. The link may be invalid or expired.",
      );

      setError(parsed.message);
      setFieldErrors(parsed.fieldErrors);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthLayout
      icon={LockKeyhole}
      title="Create new password"
      description="Choose a secure password for your account."
      sideTitle="Set a new secure password."
      sideDescription="Create a new password for your Octalve Console account using the secure reset link sent to your email."
    >
      {success ? (
        <div className="rounded-2xl border border-emerald-100 bg-emerald-50 px-4 py-3 text-sm font-medium leading-6 text-emerald-800">
          Password reset successful. Redirecting to login...
        </div>
      ) : (
        <form method="post" onSubmit={handleSubmit} className={styles.form}>
          <AuthPasswordInput
            label="New password"
            name="password"
            placeholder="Enter new password"
            value={values.password}
            autoComplete="new-password"
            required
            error={getApiFieldError(fieldErrors, "password", ["new_password"])}
            onChange={(event) => updateField("password", event.target.value)}
          />

          <AuthPasswordInput
            label="Confirm password"
            name="confirmPassword"
            placeholder="Repeat new password"
            value={values.confirmPassword}
            autoComplete="new-password"
            required
            error={getApiFieldError(fieldErrors, "confirmPassword", ["re_new_password"])}
            onChange={(event) => updateField("confirmPassword", event.target.value)}
          />

          <AuthPasswordStrength password={values.password}/>
          <ApiFormError message={error} fieldErrors={fieldErrors} />

          <div className="pt-2">
          <AuthButton disabled={isSubmitting}>
            {isSubmitting ? (
              <span className="inline-flex items-center gap-2">
                <CloudLoader size={20} contrast/>
                Resetting...
              </span>
            ) : (
              "Save new password"
            )}
          </AuthButton>
          </div>

          <p className={styles.footer}><Link href="/login" className={styles.link}>← Back to sign in</Link></p>
        </form>
      )}
    </AuthLayout>
  );
}
