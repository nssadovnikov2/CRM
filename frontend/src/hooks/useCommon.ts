import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { catalogApi, employeesApi, tagsApi, tenantApi } from "@/api";
import { useAuthStore } from "@/store/auth";
import type { Employee, Service, ServiceCategory, Tag, TenantRead } from "@/types/api";

export function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export function useCategories() {
  return useQuery({
    queryKey: ["categories"],
    queryFn: () => catalogApi.categories(),
    staleTime: 60000,
  });
}

export function useAllServices(includeInactive = false) {
  return useQuery({
    queryKey: ["services", "all"],
    queryFn: async () => {
      const page = await catalogApi.services({ page_size: 100 });
      return page.items;
    },
    select: (items) => (includeInactive ? items : items.filter((item) => item.is_active)),
    staleTime: 30000,
  });
}

export function useTags() {
  return useQuery<Tag[]>({
    queryKey: ["tags"],
    queryFn: () => tagsApi.list(),
    staleTime: 30000,
  });
}

export function useTenant() {
  return useQuery<TenantRead>({
    queryKey: ["tenant"],
    queryFn: () => tenantApi.get(),
    staleTime: 30000,
  });
}

export interface EmployeesDirectory {
  employees: Employee[];
  allEmployees: Employee[];
  isLoading: boolean;
  isAdmin: boolean;
  selfEmployeeId: string | null;
}

/** Employees available to the current user: all for admin, only self for an employee. */
export function useEmployeesDirectory(): EmployeesDirectory {
  const session = useAuthStore((state) => state.session);
  const isAdmin = session?.membership.role === "ADMIN";
  const selfEmployeeId = session?.membership.employee_id ?? null;

  const listQuery = useQuery({
    queryKey: ["employees", "directory"],
    queryFn: () => employeesApi.list({ page_size: 100 }),
    enabled: isAdmin,
    staleTime: 30000,
  });
  const selfQuery = useQuery({
    queryKey: ["employee", "self", selfEmployeeId],
    queryFn: () => employeesApi.get(selfEmployeeId as string),
    enabled: !isAdmin && Boolean(selfEmployeeId),
    staleTime: 30000,
  });

  const allEmployees = useMemo<Employee[]>(() => {
    if (isAdmin) return listQuery.data?.items ?? [];
    if (selfQuery.data) return [selfQuery.data];
    return [];
  }, [isAdmin, listQuery.data, selfQuery.data]);

  const employees = useMemo(() => allEmployees.filter((item) => item.status === "ACTIVE"), [allEmployees]);

  return {
    employees,
    allEmployees,
    isLoading: isAdmin ? listQuery.isLoading : selfQuery.isLoading,
    isAdmin,
    selfEmployeeId,
  };
}

export function servicesForEmployee(service: Service, employeeId: string | undefined): boolean {
  if (!employeeId) return true;
  return service.employee_ids.includes(employeeId);
}

export function sortByOrder(categories: ServiceCategory[] | undefined): ServiceCategory[] {
  return [...(categories ?? [])].sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name, "ru"));
}

export const CHANNEL_LABEL: Record<string, string> = {
  IN_APP: "В приложении",
  EMAIL: "Email",
  SMS: "SMS",
  TELEGRAM: "Telegram",
  PUSH: "Push",
};
