export declare function answers(port: number, host?: string, ms?: number): Promise<boolean>;
export declare function bindable(port: number, host: string): Promise<boolean>;
export declare function portTaken(port: number): Promise<'answers' | 'in use' | null>;
export declare function takenPorts(named: Record<string, number>): Promise<{ name: string; port: number; why: string }[]>;
export declare function holdPort(host: string): Promise<{ port: number; close: () => Promise<void> }>;
